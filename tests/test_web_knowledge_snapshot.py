"""网页版的公司知识快照按人各存一份（2026-11-01）。

快照里装的是「公司共享 + 刷它那个人自己的规则」：电脑版一台机器一个人，一份就够；网页版一个服务进程里好几个人，
共用一份的话谁最后刷谁的个人规则才在里面。所以绑着网页请求上下文（有账号）时快照落在这个人自己的目录，
没绑照旧这家公司那一份（2026-11-15 起按库分开：`<data_root>/knowledge/by_db/<库>/pages.json`）；体检缓存、用量记账跟着公司走（`snapshot.shared_dir()`）。
`sources.freshen` 给只读快照的那几条路（网页转格式、AI 核对）开跑之前叫：新鲜的不连库，没有或旧了才刷。

conftest 把 `snapshot.path` 换成了临时目录里的一份，这里从源码另载一份原函数换回去
（数据盘根已经是这条用例自己的空目录，写不到真盘）。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from bll import context
from bll.auth import service
from bll.config import data_root
from bll.knowledge import snapshot, sources
from bll.knowledge.model import Page

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _real_path(monkeypatch):
    spec = importlib.util.spec_from_file_location("_fresh_snapshot", ROOT / "bll" / "knowledge" / "snapshot.py")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(snapshot, "path", fresh.path)
    data_root().mkdir(parents=True, exist_ok=True)


def _ctx(username: str) -> context.RequestContext:
    ident = service.Identity(username=username, membership="pro", via="cloud", server_id="jxqc")
    return context.RequestContext(identity=ident, session_token="web-session", gls1="gls1.x.y")


def _page(slug: str, owner: str = "") -> Page:
    return Page(id=f"db:{slug}", slug=slug, title=slug, body="正文", kind="rule", owner=owner,
                source="db", status="confirmed")


def _company_dir():
    from bll.store.db_identity import db_key

    return data_root() / "knowledge" / snapshot.BY_DB / db_key()


def test_unbound_keeps_the_one_company_snapshot():
    assert context.current() is None
    assert snapshot.path() == _company_dir() / snapshot.FILE_NAME


def test_each_web_user_gets_their_own_snapshot():
    with context.bind(_ctx("张三")):
        mine = snapshot.path()
        snapshot.write([_page("common"), _page("zs-own", owner="张三")])
    with context.bind(_ctx("李四")):
        theirs = snapshot.path()
        pages, _taken = snapshot.read()
    assert mine != theirs
    assert mine != _company_dir() / snapshot.FILE_NAME
    assert pages == [], "李四读不到张三那一份（张三的个人规则不会混进李四的转格式）"
    with context.bind(_ctx("张三")):
        assert {p.slug for p in snapshot.read()[0]} == {"common", "zs-own"}


def test_audit_cache_and_usage_state_stay_with_the_company():
    from bll.rules import audit, usage

    shared = _company_dir()
    assert audit.cache_path().parent == shared
    assert usage._state_path().parent == shared
    with context.bind(_ctx("张三")):
        assert audit.cache_path().parent == shared
        assert usage._state_path().parent == shared


def test_freshen_reads_the_db_only_when_the_snapshot_is_missing_or_old(monkeypatch):
    from bll.store import db

    calls: list[str] = []

    class _Conn:
        def close(self):
            calls.append("close")

    def _load_db(conn, owner, *, cfg=None):
        calls.append(f"load:{owner}")
        snapshot.write([_page("common")])
        return [], "", "db"

    monkeypatch.setattr(db, "connect", lambda *a, **k: _Conn())
    monkeypatch.setattr(sources, "load_db", _load_db)
    with context.bind(_ctx("张三")):
        sources.freshen("张三")
        assert calls == ["load:张三", "close"], "还没有快照：连一次库、刷这个人那一份"
        calls.clear()
        sources.freshen("张三")
        assert calls == [], "刚刷过：不连库"


def test_freshen_never_raises_when_the_db_is_away(monkeypatch):
    from bll.store import db

    def _boom(*_a, **_k):
        raise db.DbUnavailable("连不上公司数据库")

    monkeypatch.setattr(db, "connect", _boom)
    with context.bind(_ctx("张三")):
        sources.freshen("张三")
        assert snapshot.read()[0] == []
