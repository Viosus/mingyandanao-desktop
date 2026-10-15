"""资源页「AI收件箱」页签那颗「检查项」：开窗、把人的动作交给 `bll/inbox/custom_items`（2026-10-14）。

用户原话：「起码要能自由的加新的检查项，而且最后不能说只用于玻璃行业。」
窗本身（`ui/widgets/inbox_items_dialog.py`）一件业务不做，这里也只是接线：读这家公司现在的清单（`custom_items.read_state`
——走 `policy.load`，读的同时记进这个进程，之后收件箱判定就用它）、新增 / 修改交 `save_item`、停用交 `stop_items`、
定级别交 `save_levels`（2026-10-14）、恢复 / 删除交 `withdraw`，每一下做完窗自己重读一遍。权限与审核全在规则中心那一道（`bll/rules/store`）：
任何人都能交，有「审核确认」的人交了当场生效；删、撤停用要「维护 AI 规则」，没有的照它的原话说。
库的读写在界面线程上（同「不算缺」小窗交收件规则那一条，人点一下做一件，几条查询）。
"""

from __future__ import annotations

import logging

from bll import errtext

_log = logging.getLogger(__name__)

#: 测试缝：给了就不 exec 检查项窗，改由它替人点（同收件箱补答窗的 `exec_dialogs` / `answer_hook`）
window_hook = None


def _item_of(draft: dict):
    from bll.inbox.custom_items import CustomItem

    return CustomItem(label=str(draft.get("label") or "").strip(), kind=str(draft.get("kind") or "text"),
                      options=tuple(str(o) for o in draft.get("options") or ()),
                      required=bool(draft.get("required", True)),
                      conds=tuple((str(k), tuple(str(v) for v in vs)) for k, vs in draft.get("conds") or ()),
                      hint=str(draft.get("hint") or "").strip(), reason=str(draft.get("reason") or "").strip())


def _ref_id(ref: str):
    from bll.rules.model import ref_kind

    _kind, num = ref_kind(str(ref or ""))
    return num


def open_window(page) -> bool:
    """开「收件检查项」窗。返回这一趟有没有存成过东西（有的话资源页让收件箱重算）。"""
    from bll.inbox import custom_items as ci
    from bll.store import db
    from ui.widgets.inbox_items_dialog import InboxItemsDialog

    changed = {"any": False}

    def read():
        conn = db.connect()
        try:
            base, layer = ci.read_state(conn)
        finally:
            conn.close()
        return ci.rows_of(base, layer), ci.controls_of(base, layer)

    def run(job):
        try:
            conn = db.connect()
        except OSError as exc:
            return None, errtext.said(exc)
        try:
            return job(conn), ""
        except Exception:  # noqa: BLE001 - 堆栈进日志，界面说人话
            _log.exception("收件检查项那一下出错")
            return None, "这一下出错了，没做成"
        finally:
            conn.close()

    def save(draft: dict, ref: str):
        got, why = run(lambda conn: ci.save_item(conn, _item_of(draft), base_ref=ref))
        if got is None:
            return False, why
        ok, said = got
        changed["any"] = changed["any"] or bool(ok)
        return ok, said

    def check(draft: dict, ref: str) -> list:
        item = _item_of(draft)
        if not item.label:
            return []
        one = ci.make_page(item)
        one.db_id = _ref_id(ref) if ref else None
        return ci.check_page(one)

    def stop(keys) -> str:
        got, why = run(lambda conn: ci.stop_items(conn, keys))
        if got is None:
            return why
        done, said = got
        changed["any"] = changed["any"] or bool(done)
        return said

    def withdraw(refs) -> str:
        got, why = run(lambda conn: ci.withdraw(conn, refs))
        if got is None:
            return why
        changed["any"] = True
        return got

    def levels(picks, level: str, reason: str) -> str:
        # 定级别（2026-10-14）：重要 / 必答 / 可不填，一项一条交给规则中心
        got, why = run(lambda conn: ci.save_levels(conn, picks, level, reason=reason))
        if got is None:
            return why
        done, said = got
        changed["any"] = changed["any"] or bool(done)
        return said

    try:
        rows, controls = read()
    except OSError as exc:
        page._hint.setText(f"收件检查项没读出来：{errtext.said(exc)}")  # noqa: SLF001
        return False
    except Exception:  # noqa: BLE001
        _log.exception("收件检查项没读出来")
        page._hint.setText("收件检查项没读出来")  # noqa: SLF001
        return False
    parent_of = getattr(page, "dialog_parent", None)
    parent = parent_of() if callable(parent_of) else page
    dlg = InboxItemsDialog(parent, rows=rows, controls=controls, save=save, stop=stop, withdraw=withdraw,
                           reload=read, check=check, levels=levels)
    try:
        if window_hook is not None:
            window_hook(dlg)
        else:
            dlg.exec()
    finally:
        dlg.deleteLater()
    return changed["any"]


__all__ = ["open_window"]
