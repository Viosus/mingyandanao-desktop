"""一键同步：客户 → 订单与图纸 → 跟进记录，三步各自容错，返回中文汇总（2026-09-05）。

入口：设置页「同步综合管理系统」按钮、AI 工具 sync_crm（走确认卡片）。接单页的「刷新」不自动拉
（公网慢）。对方表读不了（没共库、没授权、表名变了）逐步如实说，不把整次同步拖垮。
"""

from __future__ import annotations

import sqlite3

from bll.store import dbapi


def _human(exc: BaseException) -> str:
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], int):
        code = args[0]
        if code == 1142:
            return f"没有读权限（错误码 {code}）"
        if code == 1146:
            return f"表不存在（错误码 {code}）"
        return f"错误码 {code}"
    text = str(exc)
    if "no such table" in text:
        return "表不存在（当前不是共库，或还没同步过表结构）"
    return text[:80] if text else "未知原因"


def sync_all(conn: sqlite3.Connection) -> str:
    from bll.erp_link.customers import pull_customers
    from bll.erp_link.follow_ups import pull_follow_ups
    from bll.erp_link.orders import pull_external_orders

    lines: list[str] = []
    for label, fn in (("客户", pull_customers), ("订单", pull_external_orders),
                      ("跟进记录", pull_follow_ups)):
        try:
            lines.append(fn(conn))
        except dbapi.Error as exc:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            lines.append(f"{label}：读不了综合管理系统的表（{_human(exc)}）——没共库、没授权或表名变了。")
    return "\n".join(lines)
