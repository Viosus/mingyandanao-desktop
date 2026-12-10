"""订单状态跟着收件箱的结果自动标（2026-10-24，用户：状态按阶段划分，销售传资料是「信息收集中」，只缺不到 5 项时
自动显示「信息补充中」，人按键标「信息收集完全」，之后再有信息补充自动变「信息1次补充完成」「信息2次补充完成」……
要人再标一次；第一次标「收集完全」之后制图才看得见文件夹）。

四条拍板（问过用户，别再问）：这四个就是全部状态、旧的五个删了替换掉；N 按批数、累计不归零；标过一次「收集完全」就一直看得见
（`bll/auth/limits`）；「信息补充中」只数算缺的（`Tally.missing`，不含可不填），标完就不再自动退回。

状态机（码在 `bll/widgets/card_text.STATUS_ZH`，一列字串、零 DDL）
---------------------------------------------------------------
- 还没标过（`collecting` / `topping_up`、旧码 `draft`、认不出的码）：**每次 evaluate 都推**——文件夹里有客户资料文件且
  `tally.missing < status.topping_up_below`（inbox.yaml，缺省 5）→ `topping_up`，否则 `collecting`；两边来回都自动。
- 标过了（`complete` / `supplemented:N`、旧码 confirmed / quoted / delivered / closed）：**永不自动退回**。基线里没有的客户资料
  文件 id、或新的人工答案键（mode fill / confirm，`bll/inbox/answers`）出现 → N 加一写成 `supplemented:N`，基线换成当前全集。
  一批 = 一次 evaluate 看到的全部新东西（一次拖进 5 份是 1 批）。
- 旧码第一次核对到时改写成新码：confirmed 这一族改成 `complete` 并把当前全集记成基线（**不加 N**——那是老单，不是补充）；
  `draft` 按上面推。中文一样的改写（草稿→信息收集中、已确认→信息收集完全）不记更改记录。

基线（`form_drafts(form_key="order-status", order_id)` 一单一行，`bll/forms.save_draft` / `load_draft`，零 DDL）
--------------------------------------------------------------------------------------------------------
`{"files": [文件 id 升序], "answers": [人工答过的项键], "n": N, "first_complete_at", "complete_at", "complete_by", "bumped_at"}`。
`n` 是 N 的正本：人把一单退回「信息收集中」再标完，码里的 N 没了，下一批从这里接着数（累计不归零）。
这个 form_key **不进**收件箱指纹的 `d` 戳（`service.fingerprints` 只戳 inbox / order / contract），写它不会引起重算；
`evidence._drafts` 顺手把它读进 `OrderData.status_base`（同一条查询），后台一单零额外查询。

写库的几条（别退回去）
--------------------
- **自动改写不碰 `orders.updated_at`**：它在指纹的 `o` 戳里，碰了就自己触发下一轮重算；人工 `set_status` 照旧碰。
- **条件 UPDATE**（`WHERE id = ? AND status = <读到的旧码>`，看 rowcount——`dbapi` 开了 `CLIENT.FOUND_ROWS`，两边一致）：
  两台机器同时算出同一批，只有一台写得进，另一台回滚、不写基线、不记。UPDATE 之后不先 commit，`forms.save_draft`
  自己的 commit 把两样一起落；没有基线要写时才 `conn.commit()`。
- **清单没读到时不写**（`res.items` 空：missing 是 0，不是「只缺 0 项」）。
- 出错只进日志、回 None：收件箱那一轮不能因为状态没标成而垮。
- 更改记录动作沿用 `update_order_field`、字段「状态」、note「自动」（老客户端翻得出中文）。
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass

from bll import clock
from bll.widgets.card_text import SUPPLEMENTED, canonical_status, is_marked_complete, status_zh, supplemented_n

#: `form_drafts.form_key`
FORM_KEY = "order-status"
#: 缺的项少于这个数就写「信息补充中」（代码层缺省；与 `bll.inbox.config.INBOX_DEFAULTS["status"]` 同值，升级机器读不到新增段那个坑）
TOPPING_UP_BELOW = 5
#: 更改记录里「谁改的」那一格之外再带一句（人改的没有）
AUTO_NOTE = "自动"

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StatusChange:
    """一单的状态码从 `old` 改成了 `new`（原码；中文用 `card_text.status_zh`）。"""

    order_id: int
    old: str
    new: str


def threshold(settings: dict | None) -> int:
    """`status.topping_up_below`：缺的项少于它写「信息补充中」。读不出按代码缺省。"""
    try:
        got = (settings or {}).get("status") or {}
        value = int(got.get("topping_up_below", TOPPING_UP_BELOW))
        return value if value >= 0 else TOPPING_UP_BELOW
    except (TypeError, ValueError, AttributeError):
        return TOPPING_UP_BELOW


def answered_keys(answers) -> list[str]:
    """人工答过的项（`answers.FILL` / `answers.CONFIRM` 那两种 mode）的键，升序。不算缺 / 还是要问不是信息。"""
    from bll.inbox.answers import CONFIRM, FILL

    out = set()
    for key, cell in (answers or {}).items():
        if isinstance(cell, dict) and str(cell.get("mode") or "") in (FILL, CONFIRM):
            out.add(str(key))
    return sorted(out)


def file_ids(files) -> list[int]:
    """客户资料文件的 id，升序（`evidence.OrderData.files` = 五路并集、不含产物与已制合同）。"""
    out = set()
    for f in files or []:
        try:
            out.add(int(f["id"] if isinstance(f, dict) else f))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(out)


def snapshot(conn: sqlite3.Connection, order_id: int) -> tuple[list[int], list[str]]:
    """这一单现在的（文件 id, 人工答案键）——人工标「信息收集完全」时记基线用（收件箱那条路拿手上的 `OrderData`，不来这里）。"""
    from bll.inbox import answers
    from bll.store import customer_overview

    oid = int(order_id)
    files = customer_overview.order_file_marks(conn, [oid]).get(oid, [])
    return file_ids(files), answered_keys(answers.load(conn, oid))


def load_base(conn: sqlite3.Connection, order_id: int) -> dict:
    """这一单的基线；没有是 {}。"""
    from bll.forms import load_draft

    values, _at = load_draft(conn, FORM_KEY, order_id=int(order_id))
    return values if isinstance(values, dict) else {}


def _save_base(conn: sqlite3.Connection, order_id: int, base: dict) -> None:
    from bll.forms import save_draft

    save_draft(conn, FORM_KEY, base, order_id=int(order_id), title="订单状态")


def _record(conn, order_id: int, old: str, new: str, *, actor: str = "", note: str = "") -> None:
    """中文一样的改写（草稿→信息收集中、已确认→信息收集完全）不记——「X 改成 X」不是变更。"""
    if status_zh(old) == status_zh(new):
        return
    from bll.store import changelog

    changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="状态", old=status_zh(old), new=status_zh(new),
                     actor=actor, note=note)


def sync(conn: sqlite3.Connection, res, *, data=None, settings: dict | None = None) -> StatusChange | None:
    """按这一单刚算出来的收件箱结论标状态。改了码回 `StatusChange`，没改回 None（含只补了基线、别的机器先到了、出错）。

    `res`：`service.evaluate` 的 `InboxResult`（`res.order` 就是 `evidence.load` 读的那一行，码从它取，不再查）；
    `data`：同一次的 `OrderData`（后台那一单手上有：基线与人工答案都在，零额外查询）；没给就各查一条。
    `settings`：这一轮的收件箱配置（门槛在 `status.topping_up_below`）；没给就现读。"""
    try:
        return _sync(conn, res, data=data, settings=settings)
    except Exception:  # noqa: BLE001 - 状态没标成不能拖垮收件箱那一轮：原文进日志
        _log.exception("按收件箱结果标订单状态出错")
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def _sync(conn: sqlite3.Connection, res, *, data=None, settings: dict | None = None) -> StatusChange | None:
    if res is None or not getattr(res, "items", None):
        return None
    if getattr(res, "loose", False):
        return None                     # 散件审单（2026-11-08，`bll/inbox/loose.py`）：还没有订单，没有状态可标
    order = getattr(res, "order", None)
    if not isinstance(order, dict) or order.get("id") is None:
        return None
    oid = int(order["id"])
    raw = str(order.get("status") or "")
    canon = canonical_status(raw)
    files = file_ids(getattr(res, "files", None))
    if data is not None and getattr(data, "status_base", None) is not None:
        base = dict(data.status_base or {})
    else:
        base = load_base(conn, oid)
    if data is not None and getattr(data, "answers", None) is not None:
        keys = answered_keys(data.answers)
    else:
        from bll.inbox import answers

        keys = answered_keys(answers.load(conn, oid))
    now = clock.now_str()
    n = max(supplemented_n(canon), _int(base.get("n")))
    new_base: dict | None = None
    if not is_marked_complete(canon):
        # 还没标过：按收件箱推，两边来回都自动
        if settings is None:
            from bll.inbox.config import inbox_settings

            settings = inbox_settings()
        missing = _int(getattr(getattr(res, "tally", None), "missing", 0))
        target = "topping_up" if (files and missing < threshold(settings)) else "collecting"
    elif canon == "complete" and raw != "complete":
        # 旧码（confirmed / quoted / delivered / closed，或 1.6.0 客户端写的）：改写成新码、记基线，不加 N
        target = "complete"
        new_base = {**base, "files": files, "answers": keys, "n": n,
                    "first_complete_at": base.get("first_complete_at") or now,
                    "complete_at": base.get("complete_at") or now}
    elif not base:
        # 标过了却没有基线（旧版标的）：只补基线、不改码、不记
        target = raw
        new_base = {"files": files, "answers": keys, "n": n, "first_complete_at": now, "complete_at": now}
    else:
        new_files = set(files) - {_int(x) for x in base.get("files") or []}
        new_keys = set(keys) - {str(x) for x in base.get("answers") or []}
        if not new_files and not new_keys:
            return None
        n += 1
        target = f"{SUPPLEMENTED}:{n}"
        new_base = {**base, "files": files, "answers": keys, "n": n, "bumped_at": now}
    if target == raw and new_base is None:
        return None
    if target != raw:
        # 条件 UPDATE：读到的码还在才写（别的机器先到了就 rowcount 0）；不碰 updated_at（指纹 o 戳）
        cur = conn.execute("UPDATE orders SET status = ? WHERE id = ? AND status = ?", (target, oid, raw))
        if not _int(getattr(cur, "rowcount", 0)):
            conn.rollback()
            return None
    if new_base is not None:
        _save_base(conn, oid, new_base)        # 它的 commit 连同上面那条 UPDATE 一起落
    else:
        conn.commit()
    if target == raw:
        return None
    _record(conn, oid, raw, target, note=AUTO_NOTE)
    order["status"] = target                   # 手上这份结论跟库里一致（界面照它摆）
    return StatusChange(oid, raw, target)


def write_mark(conn: sqlite3.Connection, order_id: int, *, before: str = "", actor: str = "") -> None:
    """人标了「信息收集完全」（`order_ops.set_status`）：基线 := 这一单现在的文件与人工答案；`n` 保留（码里的与基线里的取大），
    `first_complete_at` 没有才填，`complete_at` / `complete_by` 这一次的。不 commit 之外的事：`save_draft` 自己 commit。"""
    from bll.store import changelog

    oid = int(order_id)
    files, keys = snapshot(conn, oid)
    base = load_base(conn, oid)
    now = clock.now_str()
    base = {**base, "files": files, "answers": keys,
            "n": max(supplemented_n(canonical_status(before)), _int(base.get("n"))),
            "first_complete_at": base.get("first_complete_at") or now,
            "complete_at": now, "complete_by": actor or changelog.actor_name()}
    _save_base(conn, oid, base)


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
