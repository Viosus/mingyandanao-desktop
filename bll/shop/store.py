"""车间草稿本的存取：任务单、版本清单、车间名单、人工指定的图纸（2026-12-02）。

四张**可选表**（`bll/store/db.py`：`shop_sheets` / `shop_revs` / `shop_crew` / `shop_marks`）：公司库上管理员没建之前，
这里的每一个函数抛 `ShopUnavailable`，`str()` 就是给人看的那一句（点名哪四张表）。标注那张表的读写在 `marks.py`。

口径
----
- **任务单的身份 = (task_no, order_uid)**：ERP 会把删掉的单号再发给别的新单，订单内码不会。同号不同内码是两张单，
  旧的那一行转 gone 留档。
- **版本只增不改**：`add_rev` 用条件 UPDATE（`cur_rev = 读到的旧值`）看 rowcount——两台排单的电脑同时出同一版，只有一台写得进，
  另一台交回 None、什么都不留。
- **状态只经 `set_state` 改**（条件 UPDATE，别的电脑先动过就交回 False）；下发、撤回、完工记更改记录，
  动作沿用 `update_order_field`（字段「车间任务单 JX….n」）——老客户端的更改记录翻得出中文。
- **车间名单**一个账号一行。工人第一次打开车间时 `crew_hello` 自登记（没有工序、不是排单的人）；
  谁是排单的人只有管理员改得了（闸在 `access.py`，这里只管存）。
- **人工指定的图纸**（排单的人把哪一页图给哪一行 / 哪一张任务单）存 `form_drafts(form_key="shop-pin:<订单号>")`，零 DDL：
  任务单出新版本、重新自动对图之后它们照样在。

SQL 里不写 SQLite 专有的 NULL 安全等于、不用 LIKE、IN 每块不超过 900 个（`dbapi` 的规矩）。纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from bll.shop import model, text

SHEETS = "shop_sheets"
REVS = "shop_revs"
CREW = "shop_crew"
MARKS = "shop_marks"
TABLES = (SHEETS, REVS, CREW, MARKS)

ROLE_WORKER = "worker"
ROLE_PLANNER = "planner"
ROLES = (ROLE_WORKER, ROLE_PLANNER)

#: 人工指定的图纸存哪（`form_drafts.form_key` 的前缀；前缀里不许有下划线——MySQL 的 LIKE 当通配，虽然这里不用 LIKE）
PIN_HEAD = "shop-pin:"
#: 工序名单（ERP 工序字典同步下来的那一份，给车间名单挑工序用）存哪
STEPS_KEY = "shop-steps"

_IN_CHUNK = 900
_LOG = logging.getLogger(__name__)

_SHEET_COLS = ("id, task_no, order_no, order_uid, erp_uid, order_id, customer, project, product, flow_json, cur_rev,"
               " state, prev_state, sort_no, only_json, mark_seq, progress_json, extra_json, released_by, released_at,"
               " synced_at, created_at, updated_at")
_CREW_COLS = "id, username, name, role, steps_json, active, seen_at, updated_by, updated_at"


class ShopUnavailable(Exception):
    """车间那四张表用不了（没建、没授权、库断了）。`str()` 是给人看的中文原因。"""


def is_missing(exc: Exception) -> bool:
    said = str(exc).lower()
    return any(t in said for t in TABLES) and ("no such table" in said or "doesn't exist" in said or "1146" in said)


def is_denied(exc: Exception) -> bool:
    said = str(exc).lower()
    return any(t in said for t in TABLES) and ("1142" in said or "command denied" in said)


def wrap(exc: Exception) -> ShopUnavailable:
    """库那边的错换成一句人话；原文只进日志（铁律 6）。"""
    if isinstance(exc, ShopUnavailable):
        return exc
    if is_missing(exc):
        return ShopUnavailable(text.MISSING)
    if is_denied(exc):
        return ShopUnavailable(text.DENIED)
    _LOG.warning("车间：库那边出错：%s: %s", type(exc).__name__, exc)
    try:
        from bll.store.dbapi import DbUnavailable

        if isinstance(exc, DbUnavailable):
            return ShopUnavailable(str(exc))
    except Exception:  # noqa: BLE001
        pass
    return ShopUnavailable(text.BROKEN)


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 回滚本身出错（连接已断）就算了
        pass


def _loads(raw, default):
    try:
        got = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return got if isinstance(got, type(default)) else default


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _now() -> str:
    from bll import clock

    return clock.now_str()


def ready(conn) -> tuple:
    """这四张表在不在、读不读得了：(True, "") 或 (False, 那一句原因)。永不抛。"""
    try:
        for table in TABLES:
            conn.execute(f"SELECT id FROM {table} LIMIT 1").fetchall()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, str(wrap(exc))
    return True, ""


# ---------------------------------------------------------------- 任务单

@dataclass
class Sheet:
    id: int = 0
    task_no: str = ""
    order_no: str = ""
    order_uid: str = ""
    erp_uid: str = ""
    order_id: int | None = None
    customer: str = ""
    project: str = ""
    product: str = ""
    flow: list = field(default_factory=list)
    cur_rev: int = 0
    state: str = model.DRAFT
    prev_state: str = ""
    sort_no: float = 0.0
    only: list = field(default_factory=list)           # 只给这几个账号；空 = 按工序自动分
    mark_seq: int = 0
    progress: dict = field(default_factory=dict)       # {"rows": 行数, "ticks": {工序: 勾了几行}, "erp": {工序: {...}}}
    extra: dict = field(default_factory=dict)
    released_by: str = ""
    released_at: str = ""
    synced_at: str = ""
    created_at: str = ""
    updated_at: str = ""

    def summary(self) -> dict:
        """列表上的一行（三端同一份键）。"""
        return {"id": self.id, "task_no": self.task_no, "order_no": self.order_no, "customer": self.customer,
                "project": self.project, "product": self.product, "flow": list(self.flow), "rev": self.cur_rev,
                "state": self.state, "state_zh": model.STATE_ZH.get(self.state, self.state),
                "sort_no": self.sort_no, "only": list(self.only), "mark_seq": self.mark_seq,
                "progress": dict(self.progress), "released_at": self.released_at, "synced_at": self.synced_at}


def _sheet(row) -> Sheet:
    r = dict(row)
    return Sheet(
        id=int(r["id"]), task_no=str(r.get("task_no") or ""), order_no=str(r.get("order_no") or ""),
        order_uid=str(r.get("order_uid") or ""), erp_uid=str(r.get("erp_uid") or ""), order_id=r.get("order_id"),
        customer=str(r.get("customer") or ""), project=str(r.get("project") or ""),
        product=str(r.get("product") or ""), flow=[str(s) for s in _loads(r.get("flow_json"), [])],
        cur_rev=int(r.get("cur_rev") or 0), state=str(r.get("state") or model.DRAFT),
        prev_state=str(r.get("prev_state") or ""), sort_no=float(r.get("sort_no") or 0.0),
        only=[str(u) for u in _loads(r.get("only_json"), [])], mark_seq=int(r.get("mark_seq") or 0),
        progress=_loads(r.get("progress_json"), {}), extra=_loads(r.get("extra_json"), {}),
        released_by=str(r.get("released_by") or ""), released_at=str(r.get("released_at") or ""),
        synced_at=str(r.get("synced_at") or ""), created_at=str(r.get("created_at") or ""),
        updated_at=str(r.get("updated_at") or ""))


def get_sheet(conn, sheet_id) -> Sheet | None:
    try:
        row = conn.execute(f"SELECT {_SHEET_COLS} FROM {SHEETS} WHERE id = ?", (int(sheet_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return _sheet(row) if row is not None else None


def find_sheet(conn, task_no: str, order_uid: str) -> Sheet | None:
    """按身份找：任务单号 + ERP 订单内码。"""
    try:
        row = conn.execute(f"SELECT {_SHEET_COLS} FROM {SHEETS} WHERE task_no = ? AND order_uid = ?",
                           (str(task_no), str(order_uid))).fetchone()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return _sheet(row) if row is not None else None


def list_sheets(conn, *, states=None, order_no: str = "", task_no: str = "") -> list:
    """任务单，照先后（sort_no，再按编号）。`states` 给了只列那几种状态；`order_no` / `task_no` 给了只列那一单的。"""
    conds, params = [], []
    states = [s for s in (states or ()) if s in model.STATES]
    if states:
        conds.append("state IN (%s)" % ",".join("?" * len(states)))
        params.extend(states)
    if order_no:
        conds.append("order_no = ?")
        params.append(str(order_no))
    if task_no:
        conds.append("task_no = ?")
        params.append(str(task_no))
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    try:
        rows = conn.execute(f"SELECT {_SHEET_COLS} FROM {SHEETS}{where} ORDER BY sort_no, id", params).fetchall()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return [_sheet(r) for r in rows]


def _next_sort_no(conn) -> float:
    row = conn.execute(f"SELECT MAX(sort_no) AS top FROM {SHEETS}").fetchone()
    top = dict(row).get("top") if row is not None else None
    return float(top or 0.0) + 1.0


def upsert_sheet(conn, task: model.ShopTask, *, order_id=None, synced_at: str = "") -> tuple:
    """按身份找到这张任务单，没有就建一行（状态待下发、排在最后）；有就把抬头几格与流程换成现在读到的。
    交回 (Sheet, 是不是新建的)。**不动状态、不动版本、不动标注**。提交由调用方做。"""
    flow = _dumps([str(s) for s in task.flow])
    try:
        found = find_sheet(conn, task.task_no, task.order_uid)
        if found is None:
            from bll.store import dbapi

            try:
                conn.execute(
                    f"INSERT INTO {SHEETS}(task_no, order_no, order_uid, erp_uid, order_id, customer, project, product,"
                    f" flow_json, sort_no, synced_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (task.task_no, task.order_no, task.order_uid, task.erp_uid, order_id, task.customer, task.project,
                     task.product, flow, _next_sort_no(conn), synced_at))
            except dbapi.IntegrityError:
                _rollback(conn)             # 别的电脑刚建了同一张：用它那一行
                found = find_sheet(conn, task.task_no, task.order_uid)
                if found is not None:
                    return found, False
                raise
            return find_sheet(conn, task.task_no, task.order_uid), True
        conn.execute(
            f"UPDATE {SHEETS} SET order_no = ?, erp_uid = ?, order_id = COALESCE(?, order_id), customer = ?,"
            f" project = ?, product = ?, flow_json = ?, synced_at = ?,"
            f" updated_at = datetime('now', '+8 hours') WHERE id = ?",
            (task.order_no, task.erp_uid, order_id, task.customer, task.project, task.product, flow,
             synced_at or found.synced_at, found.id))
        return get_sheet(conn, found.id), False
    except ShopUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


def rekey_sheet(conn, sheet_id, order_uid: str, erp_uid: str = "") -> bool:
    """把一张从已导入的任务单 PDF 建起来的单（`order_uid` 是 `local:…`）接到 ERP 的订单内码上——
    同一张任务单后来由 ERP 读到时，勾与手写接着用，不另起一行。别的行已经占着这个身份时交回 False。不提交。"""
    from bll.store import dbapi

    try:
        conn.execute(
            f"UPDATE {SHEETS} SET order_uid = ?, erp_uid = CASE WHEN ? = '' THEN erp_uid ELSE ? END,"
            f" updated_at = datetime('now', '+8 hours') WHERE id = ?",
            (str(order_uid), str(erp_uid), str(erp_uid), int(sheet_id)))
    except dbapi.IntegrityError:
        _rollback(conn)
        return False
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return True


def rev_meta(conn, sheet_id, rev) -> dict:
    """某一版的指纹与版式版本：{"content_hash", "layout_ver"}；没有这一版回 {}。"""
    try:
        row = conn.execute(f"SELECT content_hash, layout_ver FROM {REVS} WHERE sheet_id = ? AND rev = ?",
                           (int(sheet_id), int(rev))).fetchone()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    if row is None:
        return {}
    r = dict(row)
    return {"content_hash": str(r.get("content_hash") or ""), "layout_ver": int(r.get("layout_ver") or 0)}


def manifest_of(conn, sheet_id, rev=None) -> dict:
    """某一版的清单（不给 rev = 现在这一版）；没有回 {}。"""
    try:
        if rev is None:
            row = conn.execute(
                f"SELECT r.manifest_json FROM {REVS} r JOIN {SHEETS} s ON s.id = r.sheet_id AND s.cur_rev = r.rev"
                f" WHERE s.id = ?", (int(sheet_id),)).fetchone()
        else:
            row = conn.execute(f"SELECT manifest_json FROM {REVS} WHERE sheet_id = ? AND rev = ?",
                               (int(sheet_id), int(rev))).fetchone()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return _loads(dict(row).get("manifest_json"), {}) if row is not None else {}


def add_rev(conn, sheet: Sheet, manifest: dict, *, content_hash: str, layout_ver: int, by: str = "") -> int | None:
    """给这张任务单出一版：版本号 = 现在这一版 + 1。别的电脑抢先出了同一版时交回 None（什么都不留）。自己提交。"""
    new_rev = int(sheet.cur_rev) + 1
    try:
        cur = conn.execute(
            f"UPDATE {SHEETS} SET cur_rev = ?, updated_at = datetime('now', '+8 hours')"
            f" WHERE id = ? AND cur_rev = ?", (new_rev, sheet.id, int(sheet.cur_rev)))
        if int(getattr(cur, "rowcount", 0) or 0) != 1:
            _rollback(conn)
            return None
        conn.execute(
            f"INSERT INTO {REVS}(sheet_id, rev, content_hash, layout_ver, manifest_json, created_by)"
            f" VALUES(?,?,?,?,?,?)",
            (sheet.id, new_rev, str(content_hash), int(layout_ver), _dumps(manifest), str(by or "")))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        from bll.store import dbapi

        if isinstance(exc, dbapi.IntegrityError):
            return None
        raise wrap(exc)
    sheet.cur_rev = new_rev
    return new_rev


def set_state(conn, sheet: Sheet, new_state: str, *, by: str = "", log: bool = True) -> bool:
    """改状态（条件 UPDATE：别的电脑先动过就交回 False）。转 gone 时记下之前是哪一种；下发时记谁、几点。自己提交。"""
    if new_state not in model.STATES or new_state == sheet.state:
        return new_state == sheet.state
    sets = ["state = ?", "updated_at = datetime('now', '+8 hours')"]
    params: list = [new_state]
    if new_state == model.GONE:
        sets.append("prev_state = ?")
        params.append(sheet.state)
    if new_state == model.RELEASED and sheet.state in (model.DRAFT, model.WITHDRAWN):
        sets.extend(["released_by = ?", "released_at = ?"])
        params.extend([str(by or ""), _now()])
    params.extend([sheet.id, sheet.state])
    try:
        cur = conn.execute(f"UPDATE {SHEETS} SET {', '.join(sets)} WHERE id = ? AND state = ?", params)
        if int(getattr(cur, "rowcount", 0) or 0) != 1:
            _rollback(conn)
            return False
        if log:
            from bll.store import changelog

            changelog.record(conn, action="update_order_field", entity_kind="shop_sheet", entity_id=sheet.id,
                             order_id=sheet.order_id, field=f"车间任务单 {sheet.task_no}",
                             old=model.STATE_ZH.get(sheet.state, sheet.state),
                             new=model.STATE_ZH.get(new_state, new_state), commit=False)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    if new_state == model.GONE:
        sheet.prev_state = sheet.state
    sheet.state = new_state
    return True


def set_sort(conn, sheet_id, sort_no: float) -> None:
    try:
        conn.execute(f"UPDATE {SHEETS} SET sort_no = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
                     (float(sort_no), int(sheet_id)))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


def set_only(conn, sheet_id, usernames) -> None:
    names = sorted({str(u).strip() for u in (usernames or ()) if str(u).strip()})
    try:
        conn.execute(f"UPDATE {SHEETS} SET only_json = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
                     (_dumps(names), int(sheet_id)))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


def touch(conn, sheet_id, *, synced_at: str = "", erp_progress=None, extra=None) -> None:
    """同步完记一下：同步时间、ERP 报的各道工序进度（并进 progress_json 的 `erp` 那一半）、extra 里要补的几格。自己提交。"""
    try:
        row = conn.execute(f"SELECT progress_json, extra_json FROM {SHEETS} WHERE id = ?", (int(sheet_id),)).fetchone()
        if row is None:
            return
        r = dict(row)
        progress = _loads(r.get("progress_json"), {})
        merged = _loads(r.get("extra_json"), {})
        if erp_progress is not None:
            progress["erp"] = dict(erp_progress)
        if isinstance(extra, dict):
            merged.update(extra)
        conn.execute(
            f"UPDATE {SHEETS} SET synced_at = CASE WHEN ? = '' THEN synced_at ELSE ? END, progress_json = ?,"
            f" extra_json = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
            (synced_at, synced_at, _dumps(progress), _dumps(merged), int(sheet_id)))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


# ---------------------------------------------------------------- 车间名单

@dataclass
class Member:
    username: str = ""
    name: str = ""
    role: str = ROLE_WORKER
    steps: list = field(default_factory=list)
    active: bool = True
    seen_at: str = ""
    updated_by: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return {"username": self.username, "name": self.name or self.username, "role": self.role,
                "steps": list(self.steps), "active": self.active, "seen_at": self.seen_at}


def _member(row) -> Member:
    r = dict(row)
    role = str(r.get("role") or ROLE_WORKER)
    return Member(username=str(r.get("username") or ""), name=str(r.get("name") or ""),
                  role=role if role in ROLES else ROLE_WORKER,
                  steps=[str(s) for s in _loads(r.get("steps_json"), [])], active=bool(int(r.get("active") or 0)),
                  seen_at=str(r.get("seen_at") or ""), updated_by=str(r.get("updated_by") or ""),
                  updated_at=str(r.get("updated_at") or ""))


def crew(conn) -> list:
    """车间名单，照账号排。"""
    try:
        rows = conn.execute(f"SELECT {_CREW_COLS} FROM {CREW} ORDER BY username").fetchall()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return [_member(r) for r in rows]


def member(conn, username: str) -> Member | None:
    try:
        row = conn.execute(f"SELECT {_CREW_COLS} FROM {CREW} WHERE username = ?", (str(username),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return _member(row) if row is not None else None


def crew_hello(conn, username: str, name: str = "") -> Member:
    """这个账号打开车间了：名单里没有就登记一行（工人、没有工序），有就记一下最近来过、名字变了跟着换。自己提交。
    **只写账号、名字、来过的时间**——工序与是不是排单的人，这里一个字不碰。"""
    username = str(username or "").strip()
    name = str(name or "").strip()[:40]
    now = _now()
    try:
        found = member(conn, username)
        if found is None:
            from bll.store import dbapi

            try:
                conn.execute(f"INSERT INTO {CREW}(username, name, seen_at) VALUES(?,?,?)", (username, name, now))
                conn.commit()
            except dbapi.IntegrityError:
                _rollback(conn)             # 两台平板同一刻登记同一个账号
            return member(conn, username) or Member(username=username, name=name, seen_at=now)
        if (name and name != found.name) or found.seen_at[:13] != now[:13]:    # 一小时最多记一次，省得每次打开都写库
            conn.execute(f"UPDATE {CREW} SET name = CASE WHEN ? = '' THEN name ELSE ? END, seen_at = ? WHERE username = ?",
                         (name, name, now, username))
            conn.commit()
            found.seen_at = now
            found.name = name or found.name
        return found
    except ShopUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


def crew_set(conn, username: str, *, name=None, role=None, steps=None, active=None, by: str = "") -> Member:
    """排单的人改名单里的一行（没有就加一行）：名字、工序、停用、是不是排单的人。给了哪一格改哪一格。
    **权限不在这里判**（`access.py`）。记一笔更改记录 `shop_crew_set`。自己提交。"""
    username = str(username or "").strip()
    try:
        found = member(conn, username)
        if found is None:
            conn.execute(f"INSERT INTO {CREW}(username, name) VALUES(?,?)", (username, str(name or "").strip()[:40]))
            found = member(conn, username) or Member(username=username)
        new_name = found.name if name is None else str(name or "").strip()[:40]
        new_role = found.role if role is None else (role if role in ROLES else ROLE_WORKER)
        new_steps = found.steps if steps is None else [str(s).strip() for s in steps if str(s).strip()]
        new_active = found.active if active is None else bool(active)
        conn.execute(
            f"UPDATE {CREW} SET name = ?, role = ?, steps_json = ?, active = ?, updated_by = ?,"
            f" updated_at = datetime('now', '+8 hours') WHERE username = ?",
            (new_name, new_role, _dumps(new_steps), 1 if new_active else 0, str(by or ""), username))
        from bll.store import changelog

        said = []
        if new_role == ROLE_PLANNER:
            said.append(text.CREW_PLANNER)
        said.append("、".join(new_steps) if new_steps else text.CREW_NO_STEPS)
        if not new_active:
            said.append(text.CREW_STOPPED)
        changelog.record(conn, action="shop_crew_set", entity_kind="shop_crew", field=username,
                         new="；".join(said), commit=False)
        conn.commit()
    except ShopUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return member(conn, username) or Member(username=username)


# ---------------------------------------------------------------- 人工指定的图纸与工序名单（form_drafts，零 DDL）

def _draft_get(conn, form_key: str) -> dict:
    row = conn.execute("SELECT values_json FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                       (form_key,)).fetchone()
    return _loads(dict(row).get("values_json"), {}) if row is not None else {}


def _draft_put(conn, form_key: str, values: dict, title: str = "") -> None:
    payload = _dumps(values)
    row = conn.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (form_key,)).fetchone()
    if row is not None:
        conn.execute("UPDATE form_drafts SET values_json = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
                     (payload, int(dict(row)["id"])))
    else:
        conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?, NULL, ?, ?)",
                     (form_key, title, payload))
    conn.commit()


def pin_key(order_no: str) -> str:
    return PIN_HEAD + model.clean_no(order_no)[:80]


def load_pins(conn, order_no: str) -> dict:
    """这一单人工指定的图纸：`{"rows": {任务单号: {行键: [图纸页键]}}, "sheets": {任务单号: [图纸页键]},
    "none": [任务单号]（这张没有图）, "checked": {任务单号: [核过的图纸页键]}, "all": 是否全给每张任务单}`。"""
    try:
        got = _draft_get(conn, pin_key(order_no))
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return {"rows": dict(got.get("rows") or {}), "sheets": dict(got.get("sheets") or {}),
            "none": [str(t) for t in (got.get("none") or [])], "checked": dict(got.get("checked") or {}),
            "all": bool(got.get("all"))}


def save_pins(conn, order_no: str, pins: dict) -> None:
    try:
        _draft_put(conn, pin_key(order_no), pins, title="车间：人工指定的图纸")
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


def load_steps(conn) -> list:
    """工序名单（照 ERP 工序字典的先后；没同步过就是空的）。"""
    try:
        got = _draft_get(conn, STEPS_KEY)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    return [str(s) for s in (got.get("steps") or []) if str(s)]


def save_steps(conn, steps) -> None:
    names: list = []
    for step in steps or ():
        step = str(step).strip()
        if step and step not in names:
            names.append(step)
    try:
        if names != load_steps(conn):
            _draft_put(conn, STEPS_KEY, {"steps": names}, title="车间：工序名单")
    except ShopUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)


def known_steps(conn) -> list:
    """给车间名单挑工序用：ERP 工序字典那一份，后面接上任务单流程里出现过、字典里没有的。"""
    steps = load_steps(conn)
    try:
        rows = conn.execute(f"SELECT DISTINCT flow_json FROM {SHEETS}").fetchall()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        raise wrap(exc)
    for row in rows:
        for step in _loads(dict(row).get("flow_json"), []):
            if str(step) and str(step) not in steps:
                steps.append(str(step))
    return steps
