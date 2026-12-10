"""订单文件夹「外协」页签：列什么、放进 / 移出、缺省给哪几位看（2026-12-07 用户第 8 条）。

由来
----
用户 2026-12-07：「云文件夹里面在已制合同旁边加一个『外协』页签，外协人员只能看到这一个页签」。拍板：放文件时挑给哪几位外协账号
（缺省勾这个文件夹上次给过的那几位），和「外协管理」按人发是同一套——**哪份文件发给了谁**只在 `bll/store/file_shares.py`，
这里不另存一份。

这个页签列两样（`rows`）：
- 这一单发给外协的文件（`file_shares.shares_of_order` 里的那几份，单据类型是什么都算）；
- 直接放进这个页签的文件：单据类型「外协资料」（`customer_overview.OUTSOURCE_FILE_KIND`），挂在这一单上。它同已制合同那样
  不算客户资料（`_NOT_CUSTOMER_DOC_KINDS`）：审单、核对、收件箱、Ctrl+K 都不碰，也不在「文件」页签里列（`FOLDER_SKIP_KINDS`）。
外协人员只看发给他自己的那几份（`limits.files_where` 那一份判据，这里按账号再筛一遍）。

写（都要「外发给外协」那项能力，`caps.SHARE_OUT`；闸门在这里不在界面）：
- `put_files`：从电脑上放进来——逐份登记档案（不解析）+ 上云 + 单据类型记成外协资料（`folder_actions.put_tab_files`），
  再发给挑的那几位（`file_shares.set_shares`）；
- `move_in`：「文件」页签里已经有的几份挪进来（单据类型改成外协资料，已制合同不挪），再发给挑的那几位；
- `share`：给哪几位看（整份换，一个都不给 = 收回）；
- `move_out`：移出外协——收回外协可见，外协资料改回未分类（回到「文件」页签，再由人定它是什么）。

缺省给哪几位（`last_people`）：这一单上一次发的那几位（form_drafts 里这一单外协可见那几行 `updated_at` 最新的那一批）。
字只有名字、数据与结果（铁律 12），都在这里（电脑版与网页版同一份）。
"""

from __future__ import annotations

import sqlite3

from bll.store import file_shares

PUT_LABEL = "放入外协"
#: 页签的名字（同 `folder_text.SECTION_TITLES["outsource"]`）
TAB_NAME = "外协"
SHARE_LABEL = "给哪几位看"
REMOVE_LABEL = "移出外协"
#: 页签那张表的列（「给谁看」是数据：账号翻成姓名）
COLUMNS = ("文件名", "大小", "登记时间", "给谁看")
#: 挑人那一扇的标题
PICK_TITLE = "给哪几位外协看"
#: 没人可挑 / 没权限 / 没选中
NOT_ALLOWED_SAID = file_shares.NOT_ALLOWED_SAID
NO_FILES_PICKED = "没有选中文件。"
NOBODY_SAID = "外协可见：没有人"
MOVED_IN_SAID = "已挪进外协 {n} 份。"
MOVED_OUT_SAID = "已移出外协 {n} 份。"
KEPT_FINAL_SAID = "已制合同 {n} 份没有挪。"
#: 挑人那一扇按了取消
NOT_PUT_SAID = "没有放进外协。"
#: 本公司一个外协人员都没有（同 `outsource_admin.NO_OUTSOURCERS`）：放进来照放，谁都看不见
NO_OUTSOURCERS = "这家公司还没有外协人员。"
#: 后台跑着时那一句（进度在底栏）
SHARING_SAID = "正在改外协可见。"
MOVING_SAID = "正在挪文件。"


def putting_said(n: int) -> str:
    return f"正在放入外协 {int(n)} 份。"


def note(n: int) -> str:
    """页签旁边那句数：「共 N 份」/「没有外协文件」。"""
    return f"共 {int(n)} 份" if n else "没有外协文件"


def _can_write(ident=None) -> bool:
    from bll.auth import caps

    return caps.has(caps.SHARE_OUT, ident)


def file_ids(conn: sqlite3.Connection, order_id: int, ident=None) -> list[int]:
    """这个页签里有哪几份（编号，新的在前）。外协人员只认发给他自己的。"""
    from bll.auth import limits
    from bll.store.customer_overview import OUTSOURCE_FILE_KIND

    shares = file_shares.shares_of_order(conn, int(order_id))
    own = [int(r["id"]) for r in conn.execute(
        "SELECT id FROM files WHERE order_id = ? AND doc_kind = ?", (int(order_id), OUTSOURCE_FILE_KIND))]
    ids = sorted(set(shares) | set(own), reverse=True)
    if limits.is_outsourcer(ident):
        me = limits.username_of(ident)
        ids = [i for i in ids if me and me in shares.get(i, ())]
    return ids


def rows(conn: sqlite3.Connection, order_id: int, ident=None, people=None) -> list[dict]:
    """这个页签那几份，形状同「文件」页签（`customer_overview.rows_by_ids`），多两格：`shared_to`（账号）与
    `values`（表上那四格：文件名 / 大小 / 登记时间 / 给谁看——账号照 `people` 翻成姓名，名单里没有的照账号写）。"""
    from bll.auth.outsource_admin import labels_of
    from bll.store.customer_overview import rows_by_ids

    ids = file_ids(conn, order_id, ident)
    if not ids:
        return []
    shares = file_shares.shares_of_order(conn, int(order_id))
    out = []
    for r in rows_by_ids(conn, int(order_id), ids):
        users = list(shares.get(int(r["id"]), ()))
        names = "、".join(labels_of(users, people or [])) if users else NOBODY_SAID
        out.append({**r, "shared_to": users,
                    "values": [r["file_name"], r["size_text"], r["created_at"], names]})
    return out


def last_people(conn: sqlite3.Connection, order_id: int) -> list[str]:
    """这一单上一次发给外协的那几位（缺省勾他们）：外协可见那几行里 `updated_at` 最新的那一批。没发过回空。"""
    head = file_shares.HEAD
    got = conn.execute(
        f"SELECT form_key, updated_at FROM form_drafts WHERE order_id = ? AND SUBSTR(form_key, 1, {len(head)}) = ?",
        (int(order_id), head)).fetchall()
    best = ""
    users: list[str] = []
    for r in got:
        parsed = file_shares.parse_form_key(r["form_key"] if hasattr(r, "keys") else r[0])
        if parsed is None:
            continue
        at = str((r["updated_at"] if hasattr(r, "keys") else r[1]) or "")
        if at > best:
            best, users = at, [parsed[0]]
        elif at == best and parsed[0] not in users:
            users.append(parsed[0])
    return users


def put_files(conn: sqlite3.Connection, paths: list[str], order_id: int, customer: str, usernames,
              report=None, *, said_people: str = "", ident=None) -> tuple[bool, str]:
    """「放入外协」：放进来、再发给这几位（一个都没挑就只放进来，谁都看不见）。回 (成没成, 一句汇总)。"""
    from bll.store import folder_actions
    from bll.store.customer_overview import OUTSOURCE_FILE_KIND

    if not _can_write(ident):
        return False, NOT_ALLOWED_SAID
    done, said, ok = folder_actions.put_tab_files(conn, paths, int(order_id), customer, OUTSOURCE_FILE_KIND,
                                                  TAB_NAME, report)
    users = file_shares.clean_users(usernames)
    if ok and users:
        ids = [int(r.file_id) for r in done if getattr(r, "file_id", None) is not None]
        _ok, shared = file_shares.set_shares(conn, int(order_id), ids, users, said_people=said_people, ident=ident)
        said = f"{said} {shared}"
    return ok, said


def move_in(conn: sqlite3.Connection, order_id: int, ids, usernames, *, said_people: str = "",
            ident=None) -> tuple[bool, str]:
    """「移到 ▸ 外协」：这一单里已经有的几份挪进来（单据类型改成外协资料；已制合同不挪），再发给这几位。"""
    from bll.store import stores
    from bll.store.customer_overview import FINAL_CONTRACT_KIND, OUTSOURCE_FILE_KIND

    if not _can_write(ident):
        return False, NOT_ALLOWED_SAID
    fids = sorted({int(f) for f in ids or () if f is not None})
    if not fids:
        return False, NO_FILES_PICKED
    kinds = {int(r["id"]): str(r["doc_kind"] or "") for r in conn.execute(
        f"SELECT id, doc_kind FROM files WHERE id IN ({','.join('?' * len(fids))})", fids)}
    moved, kept = [], []
    for fid in fids:
        if kinds.get(fid) == FINAL_CONTRACT_KIND:
            kept.append(fid)
            continue
        if kinds.get(fid) != OUTSOURCE_FILE_KIND:
            stores.set_doc_kind(conn, fid, OUTSOURCE_FILE_KIND)
        moved.append(fid)
    bits = [MOVED_IN_SAID.format(n=len(moved))] if moved else []
    if kept:
        bits.append(KEPT_FINAL_SAID.format(n=len(kept)))
    users = file_shares.clean_users(usernames)
    if moved and users:
        _ok, shared = file_shares.set_shares(conn, int(order_id), moved, users, said_people=said_people, ident=ident)
        bits.append(shared)
    return bool(moved), "".join(bits) or NO_FILES_PICKED


def share(conn: sqlite3.Connection, order_id: int, ids, usernames, *, said_people: str = "",
          ident=None) -> tuple[bool, str]:
    """「给哪几位看」：整份换成这几位（一个都不给 = 收回）。判据就是 `file_shares.set_shares`。"""
    return file_shares.set_shares(conn, int(order_id), ids, usernames, said_people=said_people, ident=ident)


def move_out(conn: sqlite3.Connection, order_id: int, ids, *, ident=None) -> tuple[bool, str]:
    """「移出外协」：收回外协可见；外协资料改回未分类（回到「文件」页签）。"""
    from bll.store import stores
    from bll.store.customer_overview import OUTSOURCE_FILE_KIND

    if not _can_write(ident):
        return False, NOT_ALLOWED_SAID
    fids = sorted({int(f) for f in ids or () if f is not None})
    if not fids:
        return False, NO_FILES_PICKED
    shares = file_shares.shares_of_order(conn, int(order_id))
    shared = [f for f in fids if shares.get(f)]
    if shared:
        ok, said = file_shares.set_shares(conn, int(order_id), shared, [], ident=ident)
        if not ok:
            return False, said
    kinds = {int(r["id"]): str(r["doc_kind"] or "") for r in conn.execute(
        f"SELECT id, doc_kind FROM files WHERE id IN ({','.join('?' * len(fids))})", fids)}
    for fid in fids:
        if kinds.get(fid) == OUTSOURCE_FILE_KIND:
            stores.set_doc_kind(conn, fid, "unknown")
    return True, MOVED_OUT_SAID.format(n=len(fids))
