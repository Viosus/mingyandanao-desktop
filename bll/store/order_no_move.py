"""把老数据里认得出的 JX 订单号填进 `orders.order_no`（2026-10-23 只用订单号那一次）。

定位
----
用户 2026-10-23：「把现有结构里的合同号和任务单号都弃用，只用订单号，也就是 JX 开头的 ERP 系统里的唯一号」。
订单表从此多一列 `order_no`，老的 `contract_no`（混着 JX 采用号、LS 临时号、纸面合同号）、`external_order_no`
（采用的 JX 号）、`doc_no`（S 打头的单据号）、`task_sheets.task_no`（`JX…​.分单序`）一律不再当号用。
老库里这一单的 JX 号原先散在三处，这里**只读**它们认出来，填进新列。老列只动一处：过渡期还没升级的 1.5.0 按
`contract_no` 认单，那一格是空的或 LS 临时号时跟着写成认出的号（`order_ops._mirror_contract_no`，与人填号同一份；
纸面合同号、别的单已经占着这个号的不动，2026-10-23 放行审复核）。

认法（只认 JX 形态，`order_ops.is_order_no`，形态在 config/app.yaml 的 order_no.external_pattern）
------------------------------------------------------------------------------------------------
- 一单的候选：`contract_no` 是 JX 形态的、`external_order_no` 是 JX 形态的、挂在这一单上的任务单号去掉 `.n`
  之后是 JX 形态的。LS 临时号、纸面合同号（如 20260814051-1）、S 单据号**都不算**——没有 JX 号的单空着。
- 候选只有一个 → 填它；有几个不一样的 → **一个都不填**，列出来交给人（不替人挑）。
- 几单认出同一个 JX 号 → 给最像它的那一单：`contract_no` 就是它的 > `external_order_no` 是它的 > 只从任务单认出的；
  一样像就给编号最小的。其余几单空着、列出来。已经有订单号的单占着它的号，别的单认出这个号也不给。
- 只填空着的单（`order_no = ''`），反复跑不会改已有的号。

谁来跑
------
- 单机库：`db.ensure_schema` 在**补上这一列的那一刻**跑一次（`move_sqlite`），之后不再跑——人清掉的号不会被填回去。
- 公司库：管理员补列之后用 `tools/db_migrate_to_mysql.py --migrate-order-no`（缺省只印计划，`--yes` 才写）。

纯 bll、零 Qt。会抛——调用方各自说原因。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 认号的先后（越小越像）：合同号就是它 / 记过的 ERP 采用号是它 / 只从任务单认出
_RANK_CONTRACT, _RANK_EXTERNAL, _RANK_SHEET = 0, 1, 2
_RANK_ZH = {_RANK_CONTRACT: "老的合同号那一格", _RANK_EXTERNAL: "记过的 ERP 号", _RANK_SHEET: "任务单上印的号"}


@dataclass
class MovePlan:
    """搬号计划。`assign` = [(订单 id, 号, 从哪认出来的)]；`ambiguous` = [(订单 id, [几个号])]；
    `lost` = [(订单 id, 号, 给了哪一单)]；`blank` = 认不出 JX 号、空着的单数；`kept` = 本来就有号的单数。"""

    assign: list[tuple[int, str, str]] = field(default_factory=list)
    ambiguous: list[tuple[int, list[str]]] = field(default_factory=list)
    lost: list[tuple[int, str, int]] = field(default_factory=list)
    blank: int = 0
    kept: int = 0

    def lines(self) -> list[str]:
        """给人看的几句（管理员工具与单机库日志共用）。"""
        out = [f"订单号：能填 {len(self.assign)} 单，认不出 JX 号空着 {self.blank} 单，"
               f"本来就有号 {self.kept} 单。"]
        for oid, nos in self.ambiguous:
            out.append(f"  第 {oid} 单认出几个不一样的号（{'、'.join(nos)}），没填，要人定。")
        for oid, no, winner in self.lost:
            out.append(f"  第 {oid} 单认出的 {no} 已经给了第 {winner} 单，没填。")
        return out


def plan(conn) -> MovePlan:
    """只读：算出每一单该填哪个号。"""
    from bll.store.order_ops import is_order_no, normalize_order_no

    def jx(text) -> str:
        no = normalize_order_no(text)
        return no if is_order_no(no) else ""

    rows = [dict(r) for r in conn.execute(
        "SELECT id, order_no, contract_no, external_order_no FROM orders ORDER BY id")]
    sheet_bases: dict[int, list[str]] = {}
    for r in conn.execute("SELECT order_id, task_no FROM task_sheets WHERE order_id IS NOT NULL ORDER BY id"):
        base = jx(r["task_no"])
        if base:
            bases = sheet_bases.setdefault(int(r["order_id"]), [])
            if base not in bases:
                bases.append(base)

    out = MovePlan()
    taken: dict[str, int] = {}
    for r in rows:
        own = normalize_order_no(r.get("order_no"))
        if own:
            out.kept += 1
            taken.setdefault(own, int(r["id"]))
    claims: dict[str, list[tuple[int, int]]] = {}
    for r in rows:
        if normalize_order_no(r.get("order_no")):
            continue
        oid = int(r["id"])
        found: dict[str, int] = {}
        for no, rank in ((jx(r.get("contract_no")), _RANK_CONTRACT),
                         (jx(r.get("external_order_no")), _RANK_EXTERNAL),
                         *((b, _RANK_SHEET) for b in sheet_bases.get(oid, ()))):
            if no and no not in found:
                found[no] = rank
        if not found:
            out.blank += 1
            continue
        if len(found) > 1:
            out.ambiguous.append((oid, list(found)))
            continue
        (no, rank), = found.items()
        claims.setdefault(no, []).append((rank, oid))
    for no, who in claims.items():
        who.sort()
        if no in taken:
            out.lost += [(oid, no, taken[no]) for _rank, oid in who]
            continue
        rank, winner = who[0]
        out.assign.append((winner, no, _RANK_ZH[rank]))
        out.lost += [(oid, no, winner) for _rank, oid in who[1:]]
    out.assign.sort()
    out.lost.sort()
    return out


def apply(conn, the_plan: MovePlan, *, commit: bool = True) -> int:
    """照计划填。只填还空着的单（两次之间别处填过的不动）。每填一单记一笔变更日志。返回真填上的单数。"""
    from bll.store import changelog
    from bll.store.order_ops import _mirror_contract_no  # noqa: PLC2701 - 过渡期镜像只此一份

    n = 0
    for oid, no, how in the_plan.assign:
        cur = conn.execute("UPDATE orders SET order_no = ? WHERE id = ? AND order_no = ''", (no, int(oid)))
        if int(cur.rowcount or 0):
            n += 1
            changelog.record(conn, action="migrate_order_no", entity_kind="order", entity_id=int(oid),
                             order_id=int(oid), field="订单号", new=no, note=f"从{how}认出来的", commit=False)
            # 过渡期还没升级的 1.5.0 按 contract_no 认单：那一格是 LS 号、空的，跟着写成这个号（2026-10-23 放行审复核）
            _mirror_contract_no(conn, int(oid), no)
    if commit:
        conn.commit()
    return n


def move_sqlite(conn) -> list[str]:
    """单机库补上订单号那一列时跑一次（`db.ensure_schema` 调；不提交，由它提交）。返回给日志的几句。"""
    the_plan = plan(conn)
    if not (the_plan.assign or the_plan.ambiguous or the_plan.lost):
        return []
    n = apply(conn, the_plan, commit=False)
    lines = the_plan.lines()
    lines[0] = f"订单号：从老数据里填上 {n} 单，" + lines[0].split("，", 1)[1]
    return lines
