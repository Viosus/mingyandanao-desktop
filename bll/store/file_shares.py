"""哪份文件发给了哪个外协人员：判据只此一处（2026-11-02 外协）。

由来
----
用户 2026-11-02：「制作一个外协管理界面，让用户可以把指定的云文件夹里的指定文件变得"外协人员可见"。由于每个厂都有不同数量的
外协人员，需要能选择哪个或者哪几个外协人员可见。在外协人员的界面里，他只能在资源界面看到被允许看到的文件夹和文件，也只能
使用这一个功能。」谁是外协人员、谁能外发，归明之言的账号服务（`bll/auth/limits.SHARED_ONLY` / `bll/auth/caps.SHARE_OUT`，
随令牌下发）；**哪份文件发给了谁**是公司库里的数据，存在这里。

存法（零 DDL）
--------------
`form_drafts` 一人一文件一行：`form_key = "outsource-share:<账号>:<文件 id>"`、`order_id = 那一单`、`title = <账号>`、
`values_json = {"by": 谁发的, "at": 时间}`。为什么不是一人一单一行把文件 id 列在 JSON 里：外协人员看文件要在 SQL 里按文件 id 筛，
JSON 里的列表两边数据库都没法可靠地按成员筛（`||` 拼接在 MySQL 上是 OR、`dbapi` 不翻译它）；一行一个文件 id 写在 `form_key` 里，
`CAST(SUBSTR(form_key, N) AS SIGNED INTEGER)` SQLite 与 MySQL 都认（SQLite 的 CAST 类型名只看有没有 "INT"）。
`form_drafts` 的唯一索引是 `(form_key, COALESCE(order_id, -1))`，一人一文件一行正好不撞。`form_key` 是 VARCHAR(100)：
16 + 账号（≤64）+ 1 + 文件 id（≤10 位）≤ 91。共库上 `erpf_app` 没有 ALTER，不建新表；老客户端只按自己认得的 form_key 读，碰不到这些行。

SQL 那一截（`orders_sql` / `files_sql`）
--------------------------------------
**常量拼接、不走参数、不用 LIKE**（同 `bll/auth/limits.visible_sql`：`dbapi` 对带参数的语句做 `query % args`、把 `?` 换成 `%s`）。
账号只认 `[A-Za-z0-9_.-]{1,64}`（`valid_username`，同账号服务），认不对的一律 `0 = 1`——绝不拼进 SQL。
`prefix` 给手机端那种自己写表名前缀的调用方（电脑版的 `dbapi` 自己翻表名，留空）。

写（`set_shares`）
------------------
只有能外发的人（`caps.SHARE_OUT`）才写，闸门在这里不在界面；要发的文件必须在这一单名下（`customer_overview.order_file_rows`
那份五路并集，含本系统出的产物）；按「这几份文件 × 这几个人」整份换（原先发给别人的照留，没点名的文件不动）；一单记一笔
更改记录 `share_files`（字段「外协可见」、改后 = 发给了谁；收回记 `unshare_files`）。外协人员的账号要形状对，**不查账号服务**
（名单由界面从账号服务取、这里只收形状对的账号）。
"""

from __future__ import annotations

import json
import re
import sqlite3

from bll import clock

#: form_key 的开头
HEAD = "outsource-share:"
#: 更改记录的动作名
ACTION_SHARE = "share_files"
ACTION_UNSHARE = "unshare_files"
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
#: 一次最多发几份 / 发给几个人（界面上一次勾的量级；拼 SQL 的 IN 要在老 SQLite 999 个参数以内）
MAX_FILES = 400
MAX_PEOPLE = 50
#: 说法（结果一句话，铁律 12）
NOT_ALLOWED_SAID = "没有「外发给外协」权限，没有改。"
NOT_IN_ORDER_SAID = "有 {n} 份文件不在这一单名下，没有改。"
BAD_USER_SAID = "外协账号写得不对：{names}，没有改。"
SHARED_SAID = "已把 {files} 份文件发给 {people} 个外协。"
UNSHARED_SAID = "已收回 {files} 份文件的外协可见。"
NO_CHANGE_SAID = "没有改动。"


def valid_username(text) -> bool:
    return bool(_USERNAME_RE.match(str(text or "")))


def clean_users(users) -> list[str]:
    """形状对的账号，去重、照原先后。"""
    out: list[str] = []
    for u in users or ():
        u = str(u or "").strip()
        if valid_username(u) and u not in out:
            out.append(u)
    return out


def form_key(username: str, file_id: int) -> str:
    return f"{HEAD}{username}:{int(file_id)}"


def parse_form_key(key) -> tuple[str, int] | None:
    """`outsource-share:<账号>:<文件 id>` → (账号, 文件 id)；不是这种形状回 None。"""
    text = str(key or "")
    if not text.startswith(HEAD):
        return None
    rest = text[len(HEAD):]
    user, sep, fid = rest.rpartition(":")
    if not sep or not valid_username(user) or not fid.isdigit():
        return None
    return user, int(fid)


def _lit(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _head_of(username: str) -> str:
    return f"{HEAD}{username}:"


def orders_sql(username: str, id_col: str = "id", *, prefix: str = "") -> str:
    """「这一单里有发给他的文件」那一截 SQL（不带 AND、不带参数），拼在订单表上。账号形状不对 → `0 = 1`。"""
    if not valid_username(username):
        return "0 = 1"
    head = _head_of(username)
    return (f"{id_col} IN (SELECT order_id FROM {prefix}form_drafts WHERE order_id IS NOT NULL"
            f" AND SUBSTR(form_key, 1, {len(head)}) = {_lit(head)})")


def files_sql(username: str, id_col: str = "id", *, prefix: str = "") -> str:
    """「这份文件发给了他」那一截 SQL（不带 AND、不带参数），拼在文件表上。账号形状不对 → `0 = 1`。"""
    if not valid_username(username):
        return "0 = 1"
    head = _head_of(username)
    return (f"{id_col} IN (SELECT CAST(SUBSTR(form_key, {len(head) + 1}) AS SIGNED INTEGER) FROM {prefix}form_drafts"
            f" WHERE order_id IS NOT NULL AND SUBSTR(form_key, 1, {len(head)}) = {_lit(head)})")


# ---------------------------------------------------------------- 读

def shares_of_order(conn: sqlite3.Connection, order_id: int) -> dict[int, list[str]]:
    """这一单里每份发出去的文件发给了谁：`{文件 id: [账号…]}`（账号照先后）。"""
    rows = conn.execute(
        f"SELECT form_key FROM form_drafts WHERE order_id = ? AND SUBSTR(form_key, 1, {len(HEAD)}) = ?"
        " ORDER BY id", (int(order_id), HEAD)).fetchall()
    out: dict[int, list[str]] = {}
    for r in rows:
        got = parse_form_key(r["form_key"] if hasattr(r, "keys") else r[0])
        if got is None:
            continue
        user, fid = got
        names = out.setdefault(fid, [])
        if user not in names:
            names.append(user)
    return out


def shared_counts(conn: sqlite3.Connection, order_ids) -> dict[int, int]:
    """这几单里各有几份文件发出去了（发给几个人都只算一份）：`{订单 id: 份数}`，一份都没发的单不出现。"""
    ids = sorted({int(i) for i in order_ids or () if i is not None})
    out: dict[int, set] = {}
    for k in range(0, len(ids), 900):
        part = ids[k:k + 900]
        rows = conn.execute(
            f"SELECT order_id, form_key FROM form_drafts WHERE order_id IN ({','.join('?' * len(part))})"
            f" AND SUBSTR(form_key, 1, {len(HEAD)}) = ?", (*part, HEAD)).fetchall()
        for r in rows:
            got = parse_form_key(r["form_key"] if hasattr(r, "keys") else r[1])
            if got is not None:
                out.setdefault(int(r["order_id"] if hasattr(r, "keys") else r[0]), set()).add(got[1])
    return {oid: len(fids) for oid, fids in out.items()}


def orders_shared_to(conn: sqlite3.Connection, username: str) -> list[int]:
    """发给这个人的文件所在的那几单（订单 id，升序）。"""
    if not valid_username(username):
        return []
    rows = conn.execute(
        f"SELECT DISTINCT order_id FROM form_drafts WHERE order_id IS NOT NULL AND SUBSTR(form_key, 1, ?) = ?"
        " ORDER BY order_id", (len(_head_of(username)), _head_of(username))).fetchall()
    return [int(r["order_id"] if hasattr(r, "keys") else r[0]) for r in rows]


def files_shared_to(conn: sqlite3.Connection, username: str, order_id: int | None = None) -> set[int]:
    """发给这个人的文件 id（可只看一单）。"""
    if not valid_username(username):
        return set()
    head = _head_of(username)
    sql = f"SELECT form_key FROM form_drafts WHERE order_id IS NOT NULL AND SUBSTR(form_key, 1, ?) = ?"
    params: list = [len(head), head]
    if order_id is not None:
        sql += " AND order_id = ?"
        params.append(int(order_id))
    out: set[int] = set()
    for r in conn.execute(sql, params).fetchall():
        got = parse_form_key(r["form_key"] if hasattr(r, "keys") else r[0])
        if got is not None:
            out.add(got[1])
    return out


# ---------------------------------------------------------------- 写

def _can_write(ident=None) -> bool:
    from bll.auth import caps

    return caps.has(caps.SHARE_OUT, ident)


def _files_in_order(conn: sqlite3.Connection, order_id: int) -> set[int]:
    from bll.store.customer_overview import order_file_rows

    return {int(r["id"]) for r in order_file_rows(conn, int(order_id), include_outputs=True, columns="id")}


def set_shares(conn: sqlite3.Connection, order_id: int, file_ids, usernames, *, said_people: str = "",
               ident=None) -> tuple[bool, str]:
    """把这一单里这几份文件的「外协可见」整份换成这几个人（一个人都不给 = 收回）。
    返回 (成了没有, 那一句)。只改点名的那几份，别的文件原样；每一次记一笔更改记录。"""
    if not _can_write(ident):
        return False, NOT_ALLOWED_SAID
    fids = sorted({int(f) for f in file_ids or () if f is not None})[:MAX_FILES]
    if not fids:
        return False, NO_CHANGE_SAID
    raw_users = [str(u or "").strip() for u in (usernames or ()) if str(u or "").strip()]
    bad = [u for u in raw_users if not valid_username(u)]
    if bad:
        return False, BAD_USER_SAID.format(names="、".join(bad))
    users = clean_users(raw_users)[:MAX_PEOPLE]
    have = _files_in_order(conn, order_id)
    outside = [f for f in fids if f not in have]
    if outside:
        return False, NOT_IN_ORDER_SAID.format(n=len(outside))
    before = shares_of_order(conn, int(order_id))
    if all(sorted(before.get(f, [])) == sorted(users) for f in fids):
        return True, NO_CHANGE_SAID
    # 先清这几份原先的行，再按人 × 文件插（同一事务；form_key 唯一索引兜着重复）
    keys = [form_key(u, f) for f in fids for u in set(x for fs in before.values() for x in fs) | set(users)]
    for k in range(0, len(keys), 900):
        part = keys[k:k + 900]
        conn.execute(f"DELETE FROM form_drafts WHERE order_id = ? AND form_key IN ({','.join('?' * len(part))})",
                     (int(order_id), *part))
    from bll.store import changelog

    actor = changelog.actor_name()
    stamp = clock.now_str()
    body = json.dumps({"by": actor, "at": stamp}, ensure_ascii=False)
    conn.executemany(
        "INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
        [(form_key(u, f), int(order_id), u, body, stamp) for f in fids for u in users])
    said = (SHARED_SAID.format(files=len(fids), people=len(users)) if users
            else UNSHARED_SAID.format(files=len(fids)))
    changelog.record(conn, action=ACTION_SHARE if users else ACTION_UNSHARE, entity_kind="order",
                     entity_id=int(order_id), order_id=int(order_id), field="外协可见",
                     new=said_people or "、".join(users), note=f"{len(fids)} 份文件", commit=False)
    conn.commit()
    return True, said


def forget_user(conn: sqlite3.Connection, username: str) -> int:
    """一个人不再是外协时把发给他的全部收回（管理员把他改回员工时调）。返回删了几行。"""
    if not valid_username(username):
        return 0
    head = _head_of(username)
    cur = conn.execute(f"DELETE FROM form_drafts WHERE SUBSTR(form_key, 1, ?) = ?", (len(head), head))
    conn.commit()
    return int(cur.rowcount or 0)
