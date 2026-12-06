"""表格里的一行 → 它属于哪个文件。

定位（2026-08-29 用户反馈第 4、7 条）：核对页要能点开出问题的那份文件，
每个功能界面右键要能「打开其所属的文件」。

为什么需要这么一层：`bll/store/db.py` 里**没有一条 REFERENCES 约束**
（虽然连接时开了 `PRAGMA foreign_keys=ON`），表之间全靠列名约定。
把这些约定散在九个页面里各写一遍，改一次结构就要追九处。所以集中在这里。

```
orders.id ──┬── files.order_id
            ├── contracts.file_id / contracts.scan_file_id ──→ files.id
            ├── material_lists.file_id ──→ files.id
            │        └── material_lines.material_list_id ──→ material_lists.id
            │                └── quote_lines.material_line_id ──→ material_lines.id
            ├── task_sheets.file_id ──→ files.id
            │        └── task_lines.task_sheet_id ──→ task_sheets.id
            └── check_runs.order_id
                     └── check_findings.check_run_id ──→ check_runs.id
```

**查不到就说清为什么**（铁律 3）：归一词典、记录库的条目本来就不属于
任何文件，右键菜单该置灰并把原因写进 tooltip，而不是给个打不开的菜单项。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from bll.store import dbapi

#: 支持解析的表类型 → 中文名（菜单文案用）
KINDS = {
    "task_sheet": "任务单",
    "material_line": "料单行",
    "contract": "合同",
    "check_finding": "核对发现",
    "quote_line": "报价行",
    "file": "文件",
}

#: 这些表的条目**本来就不属于任何文件**，不是查不到而是没有
NO_FILE_KINDS = {
    "normalize_dict": "归一词典是全局的词表，不属于某一份文件",
    "skill_entry": "AI 的规矩是从对话里记下来的，不属于某一份文件",
    "scan_row": "识别行还在核对中、没有入库，不指向档案里的任何文件",
    "excel_row": "Excel 行属于正在编辑的这份文件",
    "price_item": "价目表是全局的，不属于某一份文件",
    "price_rule": "另加的费用是全局的，不属于某一份文件",
    "chat_message": "沟通记录不属于档案里的某一份文件",
}


@dataclass
class FileRef:
    """一行数据指向的文件。`why_not` 非空表示解析不到，里面是中文原因。"""

    file_id: int | None = None
    src_path: str = ""
    archive_path: str = ""
    doc_kind: str = ""
    kind: str = ""
    why_not: str = ""

    @property
    def ok(self) -> bool:
        """有东西可打开就算 ok。

        2026-09-14 放宽：原先只认 `file_id`，于是**按框核对出来的发现全部打不开**
        ——它们不落库、没有主键，但 `source_file` 就是磁盘上的实路径。
        消费方拿到 `file_id is None` 的 ref 时要走 `src_path`（见 `table_menu._open`）。
        """
        return (self.file_id is not None or bool(self.src_path)) and not self.why_not


def _file_row(conn: sqlite3.Connection, file_id) -> FileRef | None:
    if file_id is None:
        return None
    row = conn.execute(
        "SELECT id, src_path, archive_path, doc_kind FROM files WHERE id = ?",
        (file_id,)).fetchone()
    if row is None:
        return None
    return FileRef(file_id=int(row["id"]), src_path=row["src_path"] or "",
                   archive_path=row["archive_path"] or "",
                   doc_kind=row["doc_kind"] or "")


def needs_db(kind: str, row: dict | None = None) -> bool:
    """给这一行找所属文件要不要查库（2026-10-04 W05）。

    右键菜单原先**每一次**都先 `db.connect()` 再问 `resolve_file`——连记录库条目、词典这种
    `resolve_file` 一句库都不查的表也连（实测一次右键白等 0.40 秒，库连不上就是 8 秒）。
    这里判据与 `resolve_file` 的前几步**同一份**：本来就没有所属文件的表、还不支持的表、
    没带主键的行（按框核对的发现，路径就在行里）都不查库；为 False 时 `resolve_file(None, …)` 照样给出原因。
    """
    if kind in NO_FILE_KINDS or kind not in _FINDERS:
        return False
    if row is not None and row.get("id") is None:
        return False
    return True


#: 知识库「公司知识」「行业通识」列表的一行（2026-11-08 知识库原件）：所属文件就是这一页挂着的原件，行里带着编号与原名
KNOWLEDGE_PAGE = "knowledge_page"
#: 这一页没挂原件、或挂着的那一份这个人看不见（`originals.describe` 判过）：置灰时记的原因（不上屏，铁律 12）
NO_ORIGINAL = "这一页没有原件"


def _from_knowledge_page(row: dict) -> FileRef:
    """知识页那一行 → 它挂着的原件，**不查库**：知识库那一页在刷新时已经用 `originals.describe` 判过看不看得见，
    看得见的才把 `file_id` 与原名（`file_name`）放进行里（`PagesPanel.row_dict`）；没带就是没有（灰着）。
    `src_path` 放的是原名：「另存为…」缺省就用它，「打开所属文件」交给系统程序之前另拷一份只读副本
    （`ui/widgets/table_menu._open` 认 `kind == KNOWLEDGE_PAGE`）。"""
    raw = row.get("file_id")
    try:
        fid = int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        fid = None
    if fid is None:
        return FileRef(kind=KNOWLEDGE_PAGE, why_not=NO_ORIGINAL)
    return FileRef(file_id=fid, src_path=str(row.get("file_name") or ""), kind=KNOWLEDGE_PAGE)


def resolve_file(conn: sqlite3.Connection, kind: str, row: dict) -> FileRef:
    """给一行数据找它的文件。`row` 是表格行缓存里的那个 dict（至少要有 id）。"""
    if kind in NO_FILE_KINDS:
        return FileRef(kind=kind, why_not=NO_FILE_KINDS[kind])
    if kind == KNOWLEDGE_PAGE:
        return _from_knowledge_page(row or {})

    row_id = row.get("id")
    finder = _FINDERS.get(kind)
    if finder is None:
        return FileRef(kind=kind, why_not=f"还不支持从「{kind}」找所属文件")
    if row_id is None:
        # 按框核对的发现没有库主键（它们压根不落库），但行里带着 `source_file`
        # ——那就是磁盘上的实路径，根本不用查库。2026-09-14 之前这里一律拒绝，
        # 于是「打开所属文件」对按框发现恒置灰，理由还是「没有带出主键，没法回查数据库」
        # ——内部术语直接甩给用户（铁律 6），而且那句话本身是多余的。
        from pathlib import Path

        for key in ("source_ref", "source_file", "src_path"):
            raw = str(row.get(key) or "").strip()
            if raw and Path(raw).is_file():
                return FileRef(kind=kind, src_path=raw)
        return FileRef(kind=kind, why_not="这一条没有记下它来自哪份文件。")

    try:
        ref = finder(conn, int(row_id), row)
    except dbapi.Error as exc:
        return FileRef(kind=kind, why_not=f"查数据库出错：{exc}")

    if ref is None:
        return FileRef(kind=kind, why_not=f"这条{KINDS.get(kind, kind)}没有关联到任何文件")
    ref.kind = kind
    return ref


# ---------------------------------------------------------------- 各表的链路

def _from_task_sheet(conn, row_id: int, row: dict) -> FileRef | None:
    r = conn.execute("SELECT file_id FROM task_sheets WHERE id = ?", (row_id,)).fetchone()
    return _file_row(conn, r["file_id"]) if r else None


def _from_material_line(conn, row_id: int, row: dict) -> FileRef | None:
    r = conn.execute(
        "SELECT l.file_id FROM material_lines ml"
        " JOIN material_lists l ON l.id = ml.material_list_id"
        " WHERE ml.id = ?", (row_id,)).fetchone()
    return _file_row(conn, r["file_id"]) if r else None


def _from_contract(conn, row_id: int, row: dict) -> FileRef | None:
    r = conn.execute("SELECT file_id, scan_file_id FROM contracts WHERE id = ?",
                     (row_id,)).fetchone()
    if r is None:
        return None
    # 电子原件优先；只有扫描件时用扫描件（2026-08-27 拍板「有电子原件一律用原件」；
    # tests/test_contract_file_link.py 锁定）
    return _file_row(conn, r["file_id"]) or _file_row(conn, r["scan_file_id"])


def _from_quote_line(conn, row_id: int, row: dict) -> FileRef | None:
    r = conn.execute(
        "SELECT l.file_id FROM quote_lines q"
        " JOIN material_lines ml ON ml.id = q.material_line_id"
        " JOIN material_lists l ON l.id = ml.material_list_id"
        " WHERE q.id = ?", (row_id,)).fetchone()
    return _file_row(conn, r["file_id"]) if r else None


def _from_check_finding(conn, row_id: int, row: dict) -> FileRef | None:
    """核对发现 → 文件。

    v0.3 起 `check_findings.file_id` 由规则直接填（见 `bll/check/rules.py`）。
    老数据没有这一列的值，**降级到订单级**：把这一单的文件列出来让人挑，
    而不是假装打开了正确的那份（铁律 3）。
    """
    r = conn.execute("SELECT file_id, check_run_id FROM check_findings WHERE id = ?",
                     (row_id,)).fetchone()
    if r is None:
        return None
    direct = _file_row(conn, r["file_id"])
    if direct is not None:
        return direct

    run = conn.execute("SELECT order_id FROM check_runs WHERE id = ?",
                       (r["check_run_id"],)).fetchone()
    if run is None or run["order_id"] is None:
        return None
    # 「这一单有哪些文件」只此一份：`customer_overview.order_file_rows`（五路并集、不含本系统出的产物，
    # 与资源页这一单的文件夹同一份；2026-10-04 第五波合并）。原先只数 files.order_id：几单共用的任务单 PDF
    # 自己没挂单号，数不进来，这一单只有它的时候还说「没有关联到任何文件」；导出的文书反倒数进去了。
    from bll.store.customer_overview import order_file_rows

    n = len(order_file_rows(conn, int(run["order_id"]), columns="id"))
    if not n:
        return None
    return FileRef(why_not=(
        f"这条发现是核对多份单据时产生的，没记录具体是哪一份"
        f"（这一单共有 {n} 份文件）。"))


def _from_file(conn, row_id: int, row: dict) -> FileRef | None:
    return _file_row(conn, row_id)


_FINDERS = {
    "task_sheet": _from_task_sheet,
    "material_line": _from_material_line,
    "contract": _from_contract,
    "quote_line": _from_quote_line,
    "check_finding": _from_check_finding,
    "file": _from_file,
}


# ---------------------------------------------------------------- 移动（需求 7）

def move_task_sheets(conn: sqlite3.Connection, task_sheet_ids: list[int],
                     order_id: int | None) -> str:
    """把选中的任务单归到某个订单（`order_id=None` 表示取消归属）。返回中文结果。

    为什么需要这个（2026-08-29 实测）：ReportServer.pdf 是整个 ERP 的导出，
    380 张任务单来自 **77 个不同客户**，而库里只有 1 个订单。
    `backfill_task_sheet_orders()` 按玻璃编号交集只能自动认出 15 张，
    **剩下 365 张只能人工归属** —— 这就是用户为什么把「全选」和「移动」放在一起说，
    它们是一套批量操作。
    """
    if not task_sheet_ids:
        return "没有选中任何任务单。"
    if order_id is not None:
        row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                           (order_id,)).fetchone()
        if row is None:
            return f"没有编号为 {order_id} 的订单。"
        from bll.store.order_ops import order_said

        if str(row["order_no"] or "").strip():
            # 有号的单照旧「客户 · 订单号」（e12c762 一度只剩号、把客户丢了，全套测试逮到）
            where = f"「{row['customer'] or '未提供客户'} · {row['order_no']}」"
        else:
            where = order_said(dict(row))     # 没号的单用客户与项目认（原先丢了项目，2026-10-23 放行审）
    else:
        where = "「未归属」"

    conn.executemany("UPDATE task_sheets SET order_id = ? WHERE id = ?",
                     [(order_id, i) for i in task_sheet_ids])
    conn.commit()
    return f"已把 {len(task_sheet_ids)} 张任务单归到{where}。"


# 「移动到哪个订单」的候选列表 `orders_for_picker` 2026-10-04 卡顿与瘦身第五波删了：它只给资源页任务单表
# 右键「移动」那个挑单窗供数，那张表同日随 D2 删了，之后全仓没有一处调它（任务单归单走 AI 的
# 「归到哪一单」→ `order_ops.bind_task_sheets` → 上面的 `move_task_sheets`）。
