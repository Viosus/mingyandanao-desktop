"""订单文件夹「不公开」：只有建它的那个人看得见（2026-12-08）。判据只此一处。

由来
----
用户 2026-12-08：「需要和手机版联合发一个功能：订单文件夹创建以后可以选择不公开，只有自己可见，可以随时调整成公开。」
问过拍的三条（别再问）：
- **只有自己**：建它的那个人看得见，**本厂管理员也看不到**（同 2026-11-20 录音、2026-12-08 对话「管理员也不行」那个口径）。
  代价说在明处：那个人离职、走前没改回公开，这个文件夹就没人看得见了。
- **只有建的人能改**：「建的人」按更改记录里 `create_order` 那一笔是谁做的认（`folder_people.people_of_actor` 那份写法：
  `账号@机器` / `账号@网页` / `账号@手机` / 登录过的 ERP 助手插件 `姓名（账号）-erp-extension`），**只认账号**（`u:` 那一种；
  只按姓名记过的、单机 `本机@…`、没登录的插件认不出——那几个老文件夹改不成不公开）。新建时勾上「不公开」的，建的就是自己。
  看得见的同事一点就把大家在用的文件夹藏成自己的——这一条就是为挡这个。
- ERP 助手插件 2026-12-08 已在全部电脑上卸载弃用，插件服务不跟。

存在哪
------
`form_drafts(form_key = "order-private", order_id = N, title = <主人账号>)`，一单一行，**零 DDL**（共库上 `erpf_app` 没有 ALTER；
form_drafts 本来就有 `(form_key, order_id)` 唯一索引）。有这一行 = 不公开、主人是 title 那个账号；改回公开 = 删掉这一行。
`values_json` 只记 `{"owner": 账号}`（给人查库时看）。每改一次记一笔更改记录 `update_order_field`（字段「公开」，老客户端也翻得出中文）。

谁看不见（`hidden_sql`）
-----------------------
登录了公司账号的每一个人（**管理员也算**），看不见「不公开、主人又不是自己」的那几单——拼进 `bll/auth/limits.orders_where`，
资源页、首页、Ctrl+K、明言AI、整理 / 核对挑文件、报价、网页版、手机服务端（快照里同一份）都走它。
单机模式（没有账号）不拼：单机的库是这台机器自己的。外协人员只看发给自己的文件（`file_shares`）——
发给他是主人点过的，不因为不公开就收回（主人在文件夹的「外协」页签里能撤）。

**常量拼接、不走参数、不用 LIKE**（同 `limits.visible_sql`：`dbapi` 对带参数的语句做 `query % args`）：账号先过
`folder_people` 那份账号形状（字母数字 `_.-`），过不了就当「谁的不公开都看不见」。比账号一律 `LOWER(...)` 两边折小写
（MySQL 的排序规则本来不分大小写，SQLite 分；两边判得一样）。

**还没升级的电脑版 / 网页版 / 手机服务端不认这一行**，照旧把不公开的文件夹摆给所有人——三端同一天升级。
**这不是安全边界**（同 `limits.py`）：公司库的应用账号对 `erpf_*` 表整表可读，这里管的是这个程序给谁看什么。
"""

from __future__ import annotations

import json
import re
import sqlite3

#: 不公开那一行
FORM_KEY = "order-private"
#: 更改记录里那一格的名字与两种值（老客户端「更改记录」照原样摆这几个字）
FIELD = "公开"
SAID_PUBLIC = "公开"
SAID_PRIVATE = "不公开"
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

#: 改不成时说的那几句（只说原因，不指路——铁律 12）
NOT_LOGGED_IN_SAID = "没有登录公司账号，文件夹没有「不公开」"
UNKNOWN_CREATOR_SAID = "认不出这个文件夹是谁建的，改不成不公开"
NOT_CREATOR_SAID = "这个文件夹不是你建的，只有建的人能改"
NOT_OWNER_SAID = "这个文件夹不是你设成不公开的，只有设的人能改"
ALREADY_PRIVATE_SAID = "这个文件夹已经是不公开的"
ALREADY_PUBLIC_SAID = "这个文件夹已经是公开的"


def valid_user(name) -> bool:
    return bool(_USERNAME_RE.match(str(name or "").strip()))


def norm_user(name) -> str:
    """比账号用的写法：去空白、折小写；形状不对回空串。"""
    text = str(name or "").strip()
    return text.lower() if valid_user(text) else ""


def _lit(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


# ---------------------------------------------------------------- SQL：别人的不公开文件夹

def others_sub(me, *, prefix: str = "") -> str:
    """「主人不是 me 的不公开文件夹」那几单的编号子查询（`SELECT order_id FROM form_drafts WHERE …`）。
    `me` 形状不对 / 空 → 全部不公开的（谁的都看不见，宁可少给）。"""
    who = norm_user(me)
    sub = (f"SELECT order_id FROM {prefix}form_drafts WHERE form_key = {_lit(FORM_KEY)}"
           f" AND order_id IS NOT NULL")
    if who:
        sub += f" AND LOWER(title) <> {_lit(who)}"
    return sub


def hidden_sql(me, id_col: str = "id", *, prefix: str = "") -> str:
    """「这一单不是别人的不公开文件夹」那一截 SQL（不带 AND、不带参数）：拼在订单表上，`id_col` 是订单编号那一列。"""
    return f"{id_col} NOT IN ({others_sub(me, prefix=prefix)})"


def files_sql(me, alias: str = "", *, prefix: str = "", refs=()) -> str:
    """「这份文件不是只在别人的不公开文件夹里」那一截 SQL（拼在文件表上）。

    给**只有这一样看不见的**人用（没有「只看收集完全」、没有文件夹范围、不是外协）：没归到任何文件夹的文件照样看得见
    （他自己刚放进对话的、散件）；挂在一单他看得见的文件夹上的看得见；**只**挂在别人不公开的文件夹上的看不见。
    `refs` = 五路并集里另外四路（`customer_overview._FILE_REFS`：(表, 列)），由调用方交（这里不 import 它，免得绕圈）。"""
    col = (lambda c: f"{alias}.{c}") if alias else (lambda c: c)
    hidden = others_sub(me, prefix=prefix)
    # 第一格要先判 IS NOT NULL：没归档的文件 order_id 是 NULL，`NULL IN (...)` 是 NULL、`NOT (NULL OR …)` 还是 NULL——
    # 只要库里有一份别人的不公开文件夹，没归档的文件就整个列不出来（2026-12-09 手机服务端用例撞到）
    in_hidden = [f"({col('order_id')} IS NOT NULL AND {col('order_id')} IN ({hidden}))"] + [
        f"{col('id')} IN (SELECT {c} FROM {prefix}{table} WHERE {c} IS NOT NULL AND order_id IN ({hidden}))"
        for table, c in refs]
    in_seen = [f"({col('order_id')} IS NOT NULL AND {col('order_id')} NOT IN ({hidden}))"] + [
        f"{col('id')} IN (SELECT {c} FROM {prefix}{table} WHERE {c} IS NOT NULL AND order_id IS NOT NULL"
        f" AND order_id NOT IN ({hidden}))"
        for table, c in refs]
    return f"(NOT ({' OR '.join(in_hidden)}) OR {' OR '.join(in_seen)})"


# ---------------------------------------------------------------- 读

def _chunks(ids, n: int = 900):
    seq = sorted({int(i) for i in ids if i is not None})
    for k in range(0, len(seq), n):
        yield seq[k:k + n]


def owners(conn: sqlite3.Connection, order_ids=None) -> dict[int, str]:
    """{订单 id: 主人账号}：只列不公开的那几单。`order_ids` 不给 = 全部。"""
    base = "SELECT order_id, title FROM form_drafts WHERE form_key = ? AND order_id IS NOT NULL"
    rows: list = []
    if order_ids is None:
        rows = list(conn.execute(base, (FORM_KEY,)).fetchall())
    else:
        for part in _chunks(order_ids):
            rows += list(conn.execute(base + f" AND order_id IN ({','.join('?' * len(part))})",
                                      (FORM_KEY, *part)).fetchall())
    return {int(r["order_id"]): str(r["title"] or "").strip() for r in rows}


def owner_of(conn: sqlite3.Connection, order_id) -> str:
    """这一单不公开的话主人是谁；公开回空串。"""
    if order_id is None:
        return ""
    return owners(conn, [order_id]).get(int(order_id), "")


def creator_of_actor(actor) -> str:
    """更改记录里 `create_order` 那一笔的 actor → 建的人的账号（认不出回空串）。只认账号那一种（文件头）。"""
    from bll.store.folder_people import people_of_actor

    for key in people_of_actor(actor):
        if key.startswith("u:"):
            return key[2:]
    return ""


def creators(conn: sqlite3.Connection, order_ids) -> dict[int, str]:
    """{订单 id: 建的人的账号}（照最早那一笔 `create_order`；认不出的单不在里面）。"""
    out: dict[int, str] = {}
    for part in _chunks(order_ids):
        rows = conn.execute(
            "SELECT order_id, actor FROM change_log WHERE action = 'create_order' AND order_id IS NOT NULL"
            f" AND order_id IN ({','.join('?' * len(part))}) ORDER BY id", tuple(part)).fetchall()
        for r in rows:
            oid = int(r["order_id"])
            if oid in out:
                continue
            who = creator_of_actor(r["actor"])
            if who:
                out[oid] = who
    return out


def decide(owner, creator, me) -> dict:
    """主人（不公开的话）+ 建的人的账号 + 这个人 → {private, owner, can_toggle, why}（判据只此一份，`state` / `states` /
    订单概况那一句 SQL 取齐之后都走它）。`can_toggle` = 这个人现在能不能改（公开的单：他是建的人；不公开的单：他是主人）；
    `why` = 不能改时的原因（一句）。"""
    who = norm_user(me)
    owner = str(owner or "").strip()
    if owner:
        mine = bool(who) and owner.lower() == who
        return {"private": True, "owner": owner, "can_toggle": mine, "why": "" if mine else NOT_OWNER_SAID}
    if not who:
        return {"private": False, "owner": "", "can_toggle": False, "why": NOT_LOGGED_IN_SAID}
    creator = str(creator or "").strip()
    if not creator:
        return {"private": False, "owner": "", "can_toggle": False, "why": UNKNOWN_CREATOR_SAID}
    if creator.lower() != who:
        return {"private": False, "owner": "", "can_toggle": False, "why": NOT_CREATOR_SAID}
    return {"private": False, "owner": "", "can_toggle": True, "why": ""}


def state(conn: sqlite3.Connection, order_id, me) -> dict:
    """界面摆「改成不公开 / 改成公开」那一颗要的：{private, owner, can_toggle, why}（见 `decide`）。
    **一句 SQL 取齐**（主人 + 建的那一笔的 actor 两个标量子查询）：进文件夹那一趟只多一次往返（2026-10-04 卡顿与瘦身的账）。"""
    if order_id is None:
        return decide("", "", me)
    oid = int(order_id)
    row = conn.execute(
        "SELECT (SELECT title FROM form_drafts WHERE form_key = ? AND order_id = ?) AS owner,"
        " (SELECT actor FROM change_log WHERE action = 'create_order' AND order_id = ? ORDER BY id LIMIT 1) AS actor",
        (FORM_KEY, oid, oid)).fetchone()
    owner = str((row["owner"] if row is not None else "") or "")
    creator = creator_of_actor(row["actor"] if row is not None else "")
    return decide(owner, creator, me)


def states(conn: sqlite3.Connection, order_ids, me) -> dict[int, dict]:
    """几单一起问（卡片右键、手机列表）：{订单 id: state}，两趟查库。"""
    ids = sorted({int(i) for i in order_ids if i is not None})
    if not ids:
        return {}
    own = owners(conn, ids)
    made = creators(conn, [i for i in ids if i not in own]) if norm_user(me) else {}
    return {oid: decide(own.get(oid, ""), made.get(oid, ""), me) for oid in ids}


# ---------------------------------------------------------------- 写

def _write_row(conn: sqlite3.Connection, order_id: int, me: str) -> None:
    conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (FORM_KEY, int(order_id)))
    conn.execute("INSERT INTO form_drafts (form_key, order_id, title, values_json, updated_at)"
                 " VALUES (?, ?, ?, ?, datetime('now', '+8 hours'))",
                 (FORM_KEY, int(order_id), me, json.dumps({"owner": me}, ensure_ascii=False)))


def mark_new(conn: sqlite3.Connection, order_id: int, me, *, actor: str = "") -> None:
    """新建那一刻设成不公开（`order_ops.create_order(private=True)` 调，同一个事务里、不提交）：建的就是自己，不再查更改记录。
    没登录（账号形状不对）抛 ValueError。"""
    who = str(me or "").strip()
    if not valid_user(who):
        raise ValueError(NOT_LOGGED_IN_SAID + "。")
    _write_row(conn, order_id, who)
    from bll.store import changelog

    changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field=FIELD, old=SAID_PUBLIC, new=SAID_PRIVATE,
                     actor=actor, commit=False)


def set_private(conn: sqlite3.Connection, order_id, private: bool, me, *, actor: str = "") -> str:
    """改成不公开（`private=True`）/ 改回公开。返回一句结果；改不成抛 ValueError（中文原因）。
    判据见文件头：公开的单只有建的人能改成不公开；不公开的单只有主人能改回公开。每改一次记一笔更改记录。
    `actor` 给手机服务端那种自己记 actor 的调用方（电脑版 / 网页版留空，`changelog.actor_name` 自己取）。"""
    if order_id is None:
        raise ValueError("没有指定哪一单。")
    from bll.auth import limits

    limits.ensure_can_write()          # 外协人员动不了
    oid = int(order_id)
    who = str(me or "").strip()
    st = state(conn, oid, who)
    if private and st["private"]:
        if st["can_toggle"]:
            return ALREADY_PRIVATE_SAID + "。"
        raise ValueError(st["why"] + "。")
    if not private and not st["private"]:
        return ALREADY_PUBLIC_SAID + "。"
    if not st["can_toggle"]:
        raise ValueError(st["why"] + "。")
    from bll.store import changelog

    if private:
        _write_row(conn, oid, who)
        old, new = SAID_PUBLIC, SAID_PRIVATE
    else:
        conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (FORM_KEY, oid))
        old, new = SAID_PRIVATE, SAID_PUBLIC
    changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=oid, order_id=oid,
                     field=FIELD, old=old, new=new, actor=actor, commit=False)
    conn.commit()
    return CHANGED_PRIVATE_SAID if private else CHANGED_PUBLIC_SAID


#: 改成了说的那两句（结果）
CHANGED_PRIVATE_SAID = "已改成不公开：只有你看得见这个文件夹。"
CHANGED_PUBLIC_SAID = "已改成公开。"
