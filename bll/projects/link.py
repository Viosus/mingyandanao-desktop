"""把订单文件夹挂进项目 / 移出项目；导入之后认这一批是哪个项目的（2026-12-13）。

- **挂进**（`link`）：新挂是「只新增一条」，直接做（2026-11-05「只新增的直接做」）；已经挂在别的项目里的不在这里挪，
  交回原因（挪是改已有的，明言AI 那边弹确认卡后走 `move`）。
- **导入之后认**（`after_import`）：这一单还没挂进任何项目、里面的提料单编号前缀或表头上的项目名称对上**恰好一个**项目
  → 挂上、说一声；对上几个不猜、照实说；一个都对不上什么都不做。项目里写着需方、这一单也写着需方而两边不一样的不算对上。
- **移出**（`unlink`）：删那一行批次记录（人定过的下单日期、发货、逐行规格跟着没了——明言AI 那边弹卡时说清）。
- 每次挂、挪、移都记一笔 `change_log`（`project_link` / `project_unlink`）。

只经 `store` 读写；不改订单本身。
"""

from __future__ import annotations

import re
import unicodedata

from bll.projects import batches as bt
from bll.projects import store
from bll.projects.model import BatchState


def _norm(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def order_row(conn, order_id: int):
    return conn.execute("SELECT id, order_no, customer, project_name FROM orders WHERE id = ?",
                        (int(order_id),)).fetchone()


def folder_said(row) -> str:
    """一个文件夹给人看的叫法：订单号 > 项目名称 > 编号。"""
    if row is None:
        return "那个文件夹"
    no = str(row["order_no"] or "").strip()
    if no:
        return f"订单号「{no}」的文件夹"
    name = str(row["project_name"] or "").strip()
    return f"「{name}」那个文件夹" if name else f"文件夹 {row['id']}"


def link(conn, key: str, order_id: int, *, by: str = "") -> str:
    """把一个文件夹挂进项目（新挂）。回一句结果；挂不上的回原因（不抛）。"""
    from bll import clock
    from bll.store import changelog

    project, why = store.load_project(conn, key)
    if project is None:
        return why
    row = order_row(conn, order_id)
    if row is None:
        return "那个文件夹已经不在了。"
    state, _old = store.batch_of(conn, order_id)
    if state is not None:
        if state.project == project.key:
            return f"{folder_said(row)}已经在项目「{project.name}」里了。"
        other, _ = store.load_project(conn, state.project)
        return (f"{folder_said(row)}已经挂在项目「{other.name if other else state.project}」里，"
                "要挪到这个项目得先移出来。")
    new = BatchState(order_id=int(order_id), project=project.key, linked_at=clock.now_str(),
                     linked_by=by or changelog.actor_name())
    store.save_batch(conn, new, action="project_link", field="项目", new_value=project.name)
    return f"{folder_said(row)}挂进项目「{project.name}」了。"


def move(conn, key: str, order_id: int) -> str:
    """从别的项目挪到这个项目（人定过的那几样照带过去）。"""
    project, why = store.load_project(conn, key)
    if project is None:
        return why
    row = order_row(conn, order_id)
    if row is None:
        return "那个文件夹已经不在了。"
    state, old = store.batch_of(conn, order_id)
    if state is None:
        return link(conn, key, order_id)
    if state.project == project.key:
        return f"{folder_said(row)}已经在项目「{project.name}」里了。"
    was = state.project
    before, _why = store.load_project(conn, was)
    state.project = project.key
    store.save_batch(conn, state, old=old, action="project_link", field="项目", old_value=was, new_value=project.name)
    return f"{folder_said(row)}从项目「{before.name if before else was}」挪到「{project.name}」了。"


def unlink(conn, order_id: int) -> str:
    from bll.store import changelog

    row = order_row(conn, order_id)
    state, old = store.batch_of(conn, order_id)
    if state is None:
        return f"{folder_said(row)}不在任何项目里。"
    if not store.drop_batch(conn, order_id, old=old):
        conn.rollback()
        return store.BATCH_STALE_SAID
    changelog.record(conn, action="project_unlink", entity_kind="project_batch", entity_id=int(order_id),
                     order_id=int(order_id), field="项目", old=state.project, commit=False)
    conn.commit()
    project, _why = store.load_project(conn, state.project)
    return f"{folder_said(row)}移出项目「{project.name if project else state.project}」了。"


def candidates(conn, order_id: int) -> list:
    """这一单的表头 / 提料单对得上哪几个项目（提料单编号前缀，或表头 / 文件夹上的项目名称）。"""
    row = order_row(conn, order_id)
    if row is None:
        return []
    batch = bt.load_batch(conn, order_id)
    nos = [bt.norm_no(t.no) for t in batch.takeoffs] + [bt.norm_no(batch.form_no)]
    names = [_norm(p.fields.get("project_name")) for p in batch.plans] + [_norm(row["project_name"])]
    customer = _norm(row["customer"])
    out = []
    for _key, project, _why in store.list_projects(conn):
        if project is None:
            continue
        if project.customer and customer and _norm(project.customer) not in customer \
                and customer not in _norm(project.customer):
            continue
        by_no = any(n and any(n.startswith(bt.norm_no(p)) for p in project.takeoff_prefixes if p) for n in nos)
        by_name = any(n and any(_norm(w) and _norm(w) in n for w in project.project_names) for n in names)
        if by_no or by_name:
            out.append(project)
    return out


def after_import(conn, order_id: int) -> str:
    """导入落地之后认批次：没挂进项目、恰好对上一个项目 → 挂上并回一句；别的情形回空串或一句原因。不抛。"""
    try:
        if order_id is None or not store.has_project(conn):
            return ""
        state, _old = store.batch_of(conn, int(order_id))
        if state is not None:
            return ""
        hits = candidates(conn, int(order_id))
        if not hits:
            return ""
        if len(hits) > 1:
            return "对上了几个项目（" + "、".join(p.name for p in hits) + "），没有挂进哪一个。"
        return link(conn, hits[0].key, int(order_id), by="导入时认出")
    except Exception as exc:  # noqa: BLE001 - 认批次是导入之后顺手做的，出错不拦导入本身
        from bll.errtext import said

        return f"挂进项目没做成：{said(exc)}"
