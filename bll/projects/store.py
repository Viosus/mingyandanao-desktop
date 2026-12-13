"""项目与批次两种记录存在哪、怎么读写（零 DDL，全在公司库 `form_drafts`）。

- 项目一行：`form_key = "project:<编号>"`、`order_id` 空、`title` = 项目叫法、`values_json` = `model.project_dict`；
- 批次一行：`form_key = "project-batch:<订单 id>"`、`order_id` = 那个批次文件夹。**键里带单号**：`deletes.delete_order` 会把
  这一单名下 `form_drafts` 的 `order_id` 置空，唯一索引是 `(form_key, COALESCE(order_id, -1))`，几单都用同一个 form_key 的话
  删第二单就撞上；删单时这一行顺手删掉（`forget_batch`）。
- 列全部按 `SUBSTR(form_key, 1, N) = ?`（同 `price_adjust`）；不用 LIKE（`dbapi` 对带参数的语句做 `query % args`）。
- 写一律读了再写：带上读到的原文做条件 UPDATE，中间被别处改过就不写、抛 `STALE_SAID`（两个人同时改一个项目不会悄悄盖掉一个）。
- 每写一次记一笔 `change_log`（动作名在 `changelog.ACTION_ZH`）；只记改了哪一格、改成什么，**价钱只记在项目那一行的新值里**
  （同价目表：更改记录谁都看得到，单价这类不往日志里写——合同额、附加计费单价只记「改了」）。
"""

from __future__ import annotations

import json

from bll.projects.model import BatchState, Project, batch_dict, parse_batch, parse_project, project_dict

PROJECT_HEAD = "project:"
BATCH_HEAD = "project-batch:"

NO_PROJECT_SAID = "公司库里还没有项目。"
SEVERAL_SAID = "公司库里有 {n} 个项目（{names}），没说是哪一个。"
STALE_SAID = "这个项目刚被别处改过，这一次没有改成。"
BATCH_STALE_SAID = "这一批刚被别处改过，这一次没有改成。"
#: 单价这类不写进更改记录（同 `books` 改价目表）


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _rows(conn) -> list:
    return conn.execute(
        "SELECT id, form_key, title, values_json FROM form_drafts WHERE order_id IS NULL"
        f" AND SUBSTR(form_key, 1, {len(PROJECT_HEAD)}) = ? ORDER BY id", (PROJECT_HEAD,)).fetchall()


def _parse_row(row) -> tuple[str, Project | None, str]:
    key = str(row["form_key"])[len(PROJECT_HEAD):]
    try:
        raw = json.loads(row["values_json"] or "{}")
        return key, parse_project(key, raw, title=str(row["title"] or "")), ""
    except (ValueError, TypeError) as exc:
        return key, None, f"项目「{row['title'] or key}」读不出来：{exc}"


def list_projects(conn) -> list[tuple[str, Project | None, str]]:
    """全部项目：[(编号, 项目或 None, 读不出的原因)]，按建的先后。坏了一个照列、不抛；连不上库照常抛。"""
    return [_parse_row(r) for r in _rows(conn)]


def _names(entries) -> str:
    return "、".join(f"{p.name}（{k}）" if p else k for k, p, _ in entries)


def load_project(conn, key: str = "") -> tuple[Project | None, str]:
    """读一个项目：(项目, 读不成的原因)。`key` 空着 = 唯一的那一个；项目名也认（精确等于叫法）。"""
    raw = str(key or "").strip()
    entries = list_projects(conn)
    if not raw:
        if not entries:
            return None, NO_PROJECT_SAID
        if len(entries) > 1:
            return None, SEVERAL_SAID.format(n=len(entries), names=_names(entries))
        _k, p, why = entries[0]
        return p, why
    low = raw.casefold()
    hits = [e for e in entries if e[0] == low or (e[1] is not None and e[1].name == raw)]
    if len(hits) == 1:
        _k, p, why = hits[0]
        return p, why
    if not hits:
        tail = f"（有的是：{_names(entries)}）" if entries else ""
        return None, f"公司库里没有「{raw}」这个项目{tail}。"
    return None, SEVERAL_SAID.format(n=len(hits), names=_names(hits))


def has_project(conn) -> bool:
    row = conn.execute("SELECT id FROM form_drafts WHERE order_id IS NULL"
                       f" AND SUBSTR(form_key, 1, {len(PROJECT_HEAD)}) = ? LIMIT 1", (PROJECT_HEAD,)).fetchone()
    return row is not None


def project_row(conn, key: str):
    return conn.execute("SELECT id, title, values_json FROM form_drafts WHERE order_id IS NULL AND form_key = ?",
                        (PROJECT_HEAD + str(key),)).fetchone()


def save_project(conn, key: str, raw: dict, *, title: str = "", old: str | None = None,
                 action: str = "project_set", field: str = "", note: str = "") -> Project:
    """存一个项目（没有就新建、有就整份换），自己提交、记一笔更改记录。

    `old` 给了：只在库里还是读到的那一份时才写（读了再写那条路），不是就 ValueError(STALE_SAID)。
    先按 `parse_project` 校要存进去的那一份，过不了一个字不写。"""
    from bll import clock
    from bll.store import changelog

    project = parse_project(key, json.loads(dumps(raw)), title=title)
    payload = dumps(project_dict(project))
    now = clock.now_str()
    row = project_row(conn, key)
    if row is None:
        if old is not None:
            raise ValueError(STALE_SAID)
        cur = conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at)"
                           " VALUES(?,?,?,?,?)", (PROJECT_HEAD + key, None, project.name, payload, now))
        row_id = int(cur.lastrowid or 0) or None
        action = "project_create"
    elif old is None:
        conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?",
                     (project.name, payload, now, int(row["id"])))
        row_id = int(row["id"])
    else:
        cur = conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ?"
                           " WHERE id = ? AND values_json = ?", (project.name, payload, now, int(row["id"]), old))
        if not int(cur.rowcount or 0):
            raise ValueError(STALE_SAID)
        row_id = int(row["id"])
    changelog.record(conn, action=action, entity_kind="project", entity_id=row_id,
                     field=field or "项目", new=project.name, note=note, commit=False)
    conn.commit()
    return project


# ---------------------------------------------------------------- 批次


def _batch_rows(conn) -> list:
    return conn.execute(
        "SELECT id, form_key, order_id, values_json FROM form_drafts"
        f" WHERE SUBSTR(form_key, 1, {len(BATCH_HEAD)}) = ? AND order_id IS NOT NULL"
        " AND order_id IN (SELECT id FROM orders) ORDER BY order_id", (BATCH_HEAD,)).fetchall()


def _load(row) -> BatchState:
    try:
        raw = json.loads(row["values_json"] or "{}")
    except (TypeError, ValueError):
        raw = {}
    return parse_batch(int(row["order_id"]), raw)


def members(conn, key: str) -> dict[int, BatchState]:
    """挂在这个项目里的批次：{订单 id: 记录}（订单已删的不算）。看得见与否由调用方照 `limits` 再筛。"""
    out: dict[int, BatchState] = {}
    for row in _batch_rows(conn):
        state = _load(row)
        if state.project == key:
            out[state.order_id] = state
    return out


def all_members(conn) -> dict[int, BatchState]:
    """全部批次记录（不分项目）：资源页把挂进项目的批次收进项目卡片要用。"""
    return {int(r["order_id"]): _load(r) for r in _batch_rows(conn)}


def strip_rows(conn) -> tuple[list[dict], frozenset]:
    """资源页列表那一层要的：项目卡片（每个项目 {key, name, customer, contract_no, batches, members}）与挂进项目的
    文件夹编号。`members` 是这个项目挂着的那几批 [{order_id, order_date, category}]（人填的下单日期、人定的类别；
    悬停时那条时间线照它排，`bll/projects/timeline`）。只读；读不出的项目（存坏了）不列。"""
    members = all_members(conn)
    by_project: dict[str, list[dict]] = {}
    for st in members.values():
        by_project.setdefault(st.project, []).append(
            {"order_id": int(st.order_id), "order_date": st.order_date.isoformat() if st.order_date else "",
             "category": st.category})
    rows = []
    for key, p, _why in list_projects(conn):
        if p is None:
            continue
        mine = by_project.get(key, [])
        rows.append({"key": key, "name": p.name, "customer": p.customer, "contract_no": p.contract_no,
                     "batches": len(mine), "members": mine})
    return rows, frozenset(int(oid) for oid in members)


def batch_row(conn, order_id: int):
    return conn.execute("SELECT id, values_json FROM form_drafts WHERE form_key = ? AND order_id = ?",
                        (BATCH_HEAD + str(int(order_id)), int(order_id))).fetchone()


def batch_of(conn, order_id: int) -> tuple[BatchState | None, str | None]:
    """一批的记录与读到的原文（条件写用）；没挂进任何项目回 (None, None)。"""
    row = batch_row(conn, order_id)
    if row is None:
        return None, None
    return _load({"order_id": order_id, "values_json": row["values_json"]}), str(row["values_json"] or "")


def save_batch(conn, state: BatchState, *, old: str | None = None, action: str = "project_batch_set",
               field: str = "", old_value: str = "", new_value: str = "", commit: bool = True) -> None:
    """存一批的记录（没有就新建）。`old` 给了：读了再写，中间被改过抛 ValueError(BATCH_STALE_SAID)。"""
    from bll import clock
    from bll.store import changelog

    # 存进去之前按严格的读法再校一遍（认不得的那一格不许悄悄写进去）
    payload = dumps(batch_dict(parse_batch(state.order_id, batch_dict(state), strict=True)))
    now = clock.now_str()
    row = batch_row(conn, state.order_id)
    form_key = BATCH_HEAD + str(int(state.order_id))
    if row is None:
        if old is not None:
            raise ValueError(BATCH_STALE_SAID)
        conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                     (form_key, int(state.order_id), state.project, payload, now))
    elif old is None:
        conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?",
                     (state.project, payload, now, int(row["id"])))
    else:
        cur = conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ?"
                           " WHERE id = ? AND values_json = ?", (state.project, payload, now, int(row["id"]), old))
        if not int(cur.rowcount or 0):
            raise ValueError(BATCH_STALE_SAID)
    changelog.record(conn, action=action, entity_kind="project_batch", entity_id=int(state.order_id),
                     order_id=int(state.order_id), field=field, old=old_value, new=new_value, commit=False)
    if commit:
        conn.commit()


def drop_batch(conn, order_id: int, *, old: str | None = None) -> bool:
    """把一批移出项目（删那一行）；记更改记录由调用方做。`old` 给了：读了再删。回删没删成。"""
    form_key = BATCH_HEAD + str(int(order_id))
    if old is None:
        cur = conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (form_key, int(order_id)))
    else:
        cur = conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ? AND values_json = ?",
                           (form_key, int(order_id), old))
    return bool(int(cur.rowcount or 0))


def forget_batch(conn, order_id: int) -> None:
    """删单时顺手删这一单的批次记录（在调用方的事务里，不提交）。"""
    conn.execute("DELETE FROM form_drafts WHERE form_key = ?", (BATCH_HEAD + str(int(order_id)),))


# ---------------------------------------------------------------- 出过的对账单


def note_statement(conn, key: str, month: str, amount) -> None:
    """出了某个月的对账单：记一笔更改记录（只加一行、不改项目那一份；改价影响据此说哪几个月要重出）。"""
    from bll.store import changelog

    row = project_row(conn, key)
    changelog.record(conn, action="project_statement", entity_kind="project",
                     entity_id=int(row["id"]) if row else None, field=str(month),
                     new="" if amount is None else str(amount))


def issued_months(conn, key: str) -> set[str]:
    """这个项目出过对账单的月份（更改记录里的那几笔）。"""
    row = project_row(conn, key)
    if row is None:
        return set()
    got = conn.execute("SELECT field FROM change_log WHERE action = ? AND entity_kind = ? AND entity_id = ?",
                       ("project_statement", "project", int(row["id"]))).fetchall()
    return {str(r["field"] or "") for r in got if str(r["field"] or "")}
