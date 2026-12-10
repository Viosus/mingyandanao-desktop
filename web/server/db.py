"""网页版接口开库（2026-10-26 网页版第 1 期）。

`with open_conn() as conn:` = `bll.store.db.connect()`（已经按这一次请求的人过了公司库那道登录闸门），用完就关。
连不上公司库（`DbUnavailable` 是 OSError 的子类）→ 503，原因照电脑版说的那句（`bll/errtext.said` 原样交回中文原因）。
工作线程上 `conn_reuse` 不复用连接，每次新开（0.6～0.75 秒一条）；量过慢再给网页版加按公司的小池，不动 conn_reuse。
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from fastapi import HTTPException


@contextmanager
def open_conn() -> Iterator:
    from bll.errtext import said
    from bll.store import db

    try:
        conn = db.connect()
    except OSError as exc:
        raise HTTPException(status_code=503, detail=said(exc)) from exc
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - 关不掉不影响已经交出去的结果
            pass


def bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=400, detail=detail)


def not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=404, detail=detail)


def forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=403, detail=detail)
