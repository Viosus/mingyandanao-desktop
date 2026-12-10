"""车间草稿本在网页版进程里的版本板，与「这个人在车间里是谁」的缓存（2026-12-02）。

为什么要有：一张任务单开着时，每台平板隔几秒问一次「有没有新的勾与手写」（`GET …/sheets/{sid}/marks?after=`）。
网页版进程到公司库一次新连接要 0.6 秒以上（工作线程上不复用连接，`web/server/db.py`），车间里十几台平板每次都连，
库先被连接拖垮。所以全进程留两样，回答「没变化」时不连库：

- **版本板**：全部任务单的那一行（`store.list_sheets(conn)` 一条查询读回来的 `Sheet`，按 id 存）与读的时刻。
  **只在请求里懒刷新**：板比 `BOARD_TTL_S` 旧、而且这一次请求本来就要用它，才用这一次请求的连接重读一遍。
  不起定时线程——连库那道闸按当次请求的身份判，没绑上下文的线程开不了库。重读由调用方拿着 `LOADING` 排队：
  十个请求同时碰上旧板，只有头一个连库重读，其余的等它读完用它那一份。
- **谁**：`access.viewer` 的结果按「账号 + 他这一张令牌 + 显示名」记 `VIEWER_TTL_S` 秒（令牌换了、岗位改了就是另一格）。
  排单的人改了他的工序，最迟这么久在平板上生效；`GET …/me` 与提交标注那两条恒重算（`viewer(fresh=True)`）。

口径（别退回去）
----
- **板只用来回答「没变化」**。有没有这张单、他看不看得见、新的标注是什么，一律开连接问 bll（`service.follow`），不照板答。
- 板是按进程的：一家公司一个进程（29 号文档口径 6），不会串公司；`reset()` 在建应用时清一遍（`web/server/app.py`）。
- 这个进程自己写过一张单（`marks.append`）、或开连接读过它（`service.follow`），就把板上那一行的序号跟上（`note_head`）；
  别的进程（排单人的电脑版）写的，等板过期那一下读到——平板上最迟晚 `BOARD_TTL_S` + 一次轮询。
- 序号只会往大走：重读回来的比板上记着的还小（读在写之前起的头），留大的那个。

这里没有判据：看不看得见、能不能写只在 `bll/shop/access.py`。零 Qt。
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import time

from bll.shop import access, pages, store

#: 版本板多久算旧（秒）：旧了、又正好有请求要用它，才重读。平板之间互相写的都经这个进程（提交时 `note_head` 当场把板跟上），
#: 只有排单人电脑版那边的改动（下发、撤回、同步出新版、排单那一层的手写）要等板过期才看得到。取 6 秒（不小于平板轮询的
#: `marks.poll_s` 缺省 4 秒）：只有一台平板开着一张单时，轮询不会回回都碰上旧板去连库（新连一次公司库 0.6 秒以上）
BOARD_TTL_S = 6.0
#: 「这个人在车间里是谁」记多久（秒）
VIEWER_TTL_S = 20.0
#: 页图缓存隔多久清一次（秒）；清到 `shop.yaml` 的 `pages.cache_mb` 以内（`pages.prune`）
PRUNE_EVERY_S = 600.0
#: 记着的人最多这么多格；满了先扔过期的，还满就全扔（再问一次库而已）
_VIEWERS_MAX = 500

#: 板旧了要重读时排队用（调用方拿着它开连接、调 `row_of`）
LOADING = threading.Lock()
_LOCK = threading.Lock()
_BOARD: dict = {"at": None, "rows": {}}
_VIEWERS: dict = {}
_PRUNED: dict = {"at": None}
_LOG = logging.getLogger(__name__)


def reset() -> None:
    """板与记着的人全清掉（建应用时调一次；测试里换了库也调它）。"""
    with _LOCK:
        _BOARD["at"], _BOARD["rows"] = None, {}
        _VIEWERS.clear()
        _PRUNED["at"] = None


# ---------------------------------------------------------------- 谁

def _slot(ctx) -> tuple:
    return (str(ctx.username), str(ctx.gls1), str(ctx.display_name))


def known_viewer(ctx):
    """还记着的那个人（没过 `VIEWER_TTL_S`）；没记着回 None。不连库。"""
    now = time.monotonic()
    with _LOCK:
        hit = _VIEWERS.get(_slot(ctx))
    if hit is not None and now - hit[0] < VIEWER_TTL_S:
        return hit[1]
    return None


def viewer(conn, ctx, *, fresh: bool = False):
    """他在车间里是谁（`access.viewer`）。`fresh` = 不用记着的、现算一遍并记下。
    表没建 / 库断了抛 `store.ShopUnavailable`。"""
    if not fresh:
        hit = known_viewer(ctx)
        if hit is not None:
            return hit
    v = access.viewer(conn, ctx.identity)
    now = time.monotonic()
    with _LOCK:
        if len(_VIEWERS) >= _VIEWERS_MAX:
            for slot in [s for s, (at, _v) in _VIEWERS.items() if now - at >= VIEWER_TTL_S]:
                del _VIEWERS[slot]
            if len(_VIEWERS) >= _VIEWERS_MAX:
                _VIEWERS.clear()
        _VIEWERS[_slot(ctx)] = (now, v)
    return v


# ---------------------------------------------------------------- 版本板

def peek(sheet_id) -> tuple:
    """(板还新不新, 板上这张单的那一行 | None)。不连库。"""
    now = time.monotonic()
    with _LOCK:
        at = _BOARD["at"]
        return (at is not None and now - at < BOARD_TTL_S), _BOARD["rows"].get(int(sheet_id))


def row_of(conn, sheet_id):
    """板上这张单的那一行（没有回 None）；板旧了先用这一次请求的连接重读一遍。调用方拿着 `LOADING`。
    表没建 / 库断了抛 `store.ShopUnavailable`（板原样留着）。"""
    fresh, row = peek(sheet_id)
    if fresh:
        return row
    started = time.monotonic()
    rows = {int(s.id): s for s in store.list_sheets(conn)}
    with _LOCK:
        for sid, old in _BOARD["rows"].items():
            new = rows.get(sid)
            if new is not None and old.mark_seq > new.mark_seq:
                rows[sid] = dataclasses.replace(new, mark_seq=old.mark_seq)
        _BOARD["at"], _BOARD["rows"] = started, rows
    return rows.get(int(sheet_id))


def note_head(head: dict) -> None:
    """这个进程刚从库里拿到一张单现在的 head（`marks.append` 写完交回的、`service.follow` 读到的）：板上那一行的序号跟上。
    板上没有这一行、或状态 / 版本和 head 对不上：把板标成旧的，下一次要用时重读。"""
    sid = int(head.get("id") or 0)
    seq = int(head.get("mark_seq") or 0)
    with _LOCK:
        row = _BOARD["rows"].get(sid)
        if row is None or row.state != head.get("state") or row.cur_rev != int(head.get("rev") or 0):
            _BOARD["at"] = None
        elif seq > row.mark_seq:
            _BOARD["rows"][sid] = dataclasses.replace(row, mark_seq=seq)


# ---------------------------------------------------------------- 页图缓存

def prune_pages() -> None:
    """页图缓存隔 `PRUNE_EVERY_S` 清一次（超过上限从最久没用的删，`pages.prune`）。清不成只进日志。"""
    now = time.monotonic()
    with _LOCK:
        at = _PRUNED["at"]
        if at is not None and now - at < PRUNE_EVERY_S:
            return
        _PRUNED["at"] = now
    try:
        pages.prune()
    except OSError as exc:
        _LOG.warning("车间：清页图缓存出错：%s", exc)
