"""资源页：ERP 里删掉了的订单，订单文件夹上的号与录入状态跟着清掉（2026-12-13，判据与写库在 `bll/erp_api/gone.py`）。

用户 2026-12-13：「在erp里删除了订单以后订单文件夹的订单号和录入状态都没刷新」。两处用：

1. **进文件夹**（`OrdersActivity._fill_final` 摆「已制合同」那一下，`schedule`）：「已制合同」里有一份记着 ERP 单号、这台电脑连得上 ERP
   （本厂资料有 ERP 地址、存了 ERP 账号）、这一单离上一次核过了本厂资料 `erp.gone_check_minutes` 分钟（缺省 10，0 = 进文件夹不核），
   就在后台核一次；清掉了什么，页面还开着这一单就重列、提示条上说一句。
2. **点「录进 ERP」**（`run(then=)`）：要录的那一份记着已经录过、审核没走完（资源页 `_erp_push_gate`），或文件夹那一行一份都不用录了
   （`push_folder_to_erp`）：先在后台核一次，清掉了就接着录，没清掉照原来说。

核不成（连不上 ERP、ERP 报错）一个字不改、不说（进文件夹那一支只进运行记录；点「录进 ERP」那一支照原来的说法走）。
后台活一律 `upload_tasks.run_task`（只读 ERP、写的是公司库那几格，关窗时不为它先问一句、照样等它停）。
测试与自检 `AUTO = False`（进文件夹那一支不起）；点「录进 ERP」那一支照常（用例用假 ERP）。纯界面接线，判据一样不在这里。
"""

from __future__ import annotations

import logging
import time

#: 进文件夹时后台核不核（conftest 会话级、`main._isolate_db_for_selftest` 关；要测的用例自己打开）
AUTO = True

_log = logging.getLogger(__name__)
#: 这个进程里每一单上一次核的时刻（`time.monotonic()`）与正在核的那几单
_LAST: dict = {}
_RUNNING: set = set()


def usable() -> bool:
    """这台电脑连得上 ERP 吗：本厂资料里有 ERP 地址、存了 ERP 账号（同 `ErpPushFlow._precheck`，不连网）。"""
    from urllib.parse import urlsplit

    from bll.erp_api import account as erp_account
    from bll.erp_api import session as erp_session
    from bll.erp_web import configured_url

    try:
        host = urlsplit(erp_session.origin_of(configured_url())).hostname or ""
    except erp_session.ErpError:
        return False
    return bool(host) and erp_account.saved(host)


def mark(order_id) -> None:
    """这一单刚核过 / 刚录过：进文件夹那一支隔 `gone_check_minutes` 再核（录完那一下重列时不马上又核一遍）。"""
    if isinstance(order_id, int):
        _LAST[order_id] = time.monotonic()


def _every_s() -> float:
    try:
        from bll.erp_api.settings import order_settings

        return float(order_settings().get("gone_check_minutes") or 0) * 60
    except Exception:  # noqa: BLE001 - 读不出本厂资料就不在进文件夹时核
        return 0.0


def schedule(page, order_id, final_rows) -> None:
    """进文件夹那一支（见文件头 1）。`final_rows`：「已制合同」那几行（`erp_entry.attach_states` 记着 `erp_nos`）。"""
    if not AUTO or not isinstance(order_id, int) or order_id in _RUNNING:
        return
    if not any(r.get("erp_nos") for r in final_rows or () if isinstance(r, dict)):
        return
    every = _every_s()
    last = _LAST.get(order_id)
    if every <= 0 or (last is not None and time.monotonic() - last < every):
        return
    if not usable():
        return
    mark(order_id)
    run(page, order_id)


def _shows(page, order_id) -> bool:
    try:
        return page.current_order_id() == order_id
    except Exception:  # noqa: BLE001 - 页面没有当前单这一说：不重列
        return False


def run(page, order_id: int, *, file_id=None, then=None) -> None:
    """后台核一次这一单（给了 `file_id` 只核那一份已制合同的那一行）。清掉了什么：页面还开着这一单就叫 `after_erp_push`
    重列、提示条上说那一句。`then(清掉的那一句, 核成没有)` 在界面线程上叫（核不成是 ("", False)）。"""
    from activity import upload_tasks

    _RUNNING.add(order_id)

    def job(conn, _report):
        from bll.erp_api import gone
        from bll.erp_api import session as erp_session

        try:
            session = erp_session.open_session()
        except erp_session.ErpError as exc:
            return None, exc.said, False
        try:
            return gone.check_order(session, conn, order_id, file_id=file_id), "", True
        except erp_session.ErpError as exc:
            return None, exc.said, False
        finally:
            session.close()

    def done(payload, said, ok):
        _RUNNING.discard(order_id)
        cleared = payload if ok and isinstance(payload, str) else ""
        if not ok:
            _log.warning("核 ERP 里的单没成：%s", said)
        if cleared:
            if _shows(page, order_id):
                after = getattr(page, "after_erp_push", None)
                if callable(after):
                    after()
                hint = getattr(page, "_hint", None)
                if hint is not None:
                    hint.setText(cleared)
            notify = getattr(page, "notify_stage_changed", None)
            if callable(notify):
                notify()
        if callable(then):
            then(cleared, bool(ok))

    upload_tasks.run_task(page, job, label="正在核 ERP 里的单", on_done=done, transfer=False, ask_on_quit=False)
