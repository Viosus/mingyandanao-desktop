# -*- coding: utf-8 -*-
"""网页版的请求上下文（`bll/context.py`，2026-10-26 网页版第 0 期）。

锁三件事：
- **没绑上下文时逐字照旧**：电脑版从不调 `bind`，身份照旧读凭据文件、更改记录照旧写「账号@机器名」、
  本会话文件与手写待办照旧落数据盘上那一份——这是改共享 bll 的前提（铁律 11 与计划第六节）；
- 绑了之后这几处按「这一次请求的人」取值，并且一路带到 `display_name` / `shown_name` / 看价 / 能力 / 限制 /
  公司库那道登录闸门，不碰磁盘上的凭证；
- 上下文不串：两个线程各绑各的；不绑的线程（普通 `threading.Thread`）看不见别人的；`bind` 出来就放回原样。
外加一条：`bll/context.py` 只用标准库（销售端服务器拷一份 `bll/` 快照在自己的环境里 import）。
"""

from __future__ import annotations

import ast
import contextvars
import json
import socket
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import context  # noqa: E402
from bll.ai import session_files  # noqa: E402
from bll.auth import caps, limits, service  # noqa: E402
from bll.auth.tokens import sign_gls1  # noqa: E402
from bll.store import changelog  # noqa: E402
from bll.todos import local_store  # noqa: E402

_SECRET = "s3cret-not-real"


def _future() -> str:
    return (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds")


def _file_cfg(tmp_path: Path) -> dict:
    """磁盘上有一份「王五」的凭证：电脑版那条路读到的应该是他。"""
    token = sign_gls1(_SECRET, "王五", "basic", "jxqc", _future())
    cred = tmp_path / "credential.json"
    cred.write_text(json.dumps({"token": token, "username": "王五", "name": "王五本名",
                                "session_token": "disk-session",
                                "saved_at": datetime.now().isoformat(timespec="seconds")}),
                    encoding="utf-8")
    return {"enabled": True, "cloud_secret": _SECRET, "credential_path": str(cred), "server_id": "jxqc"}


def _real_todo_path(monkeypatch):
    """conftest 把 `local_store.path` 整个换成了临时路径（会话级与每个用例各一层）：这里要验的正是那个函数本身，
    所以从源码另载一份、换回去。数据盘根已经是这条用例自己的空目录（`_isolate_data_root`），写不到真盘。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_fresh_local_store", ROOT / "bll" / "todos" / "local_store.py")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(local_store, "path", fresh.path)


def _ctx(username: str = "张三", membership: str = "pro", *, caps_=("kb.edit",), limits_=()) -> context.RequestContext:
    ident = service.Identity(username=username, membership=membership, via="cloud",
                             server_id="jxqc", caps=caps_, limits=limits_)
    return context.RequestContext(identity=ident, session_token="web-session", gls1="gls1.x.y",
                                  display_name=f"{username}本名")


# ================================================================ 没绑：逐字照旧

def test_unbound_is_none_everywhere_on_the_desktop():
    assert context.current() is None


def test_unbound_identity_and_credential_still_come_from_the_file(tmp_path):
    cfg = _file_cfg(tmp_path)
    who = service.current_identity(cfg)
    assert (who.username, who.membership, who.via) == ("王五", "basic", "cloud")
    assert service.read_credential(cfg)["session_token"] == "disk-session"
    assert service.display_name(cfg) == "王五本名"
    assert service.shown_name(cfg=cfg) == "王五本名"


def test_unbound_actor_is_account_at_hostname():
    actor = changelog.actor_name()
    host = socket.gethostname()
    if host:
        assert actor.endswith("@" + host)
    assert "@网页" not in actor


def test_unbound_files_stay_where_they_were(monkeypatch):
    _real_todo_path(monkeypatch)
    from bll.config import data_path, data_root

    assert session_files._path() == Path(data_path("cache", "chat_session_files.json"))
    assert local_store.path() == data_root() / local_store.FILE_NAME


def test_user_dir_refuses_without_a_context():
    try:
        context.user_dir("x")
    except RuntimeError:
        return
    raise AssertionError("没有上下文时 user_dir 应当拒绝，调用方必须先判 current()")


# ================================================================ 绑了：按这一次请求的人

def test_bound_identity_wins_over_the_file_and_is_restored_after(tmp_path):
    cfg = _file_cfg(tmp_path)
    with context.bind(_ctx()):
        who = service.current_identity(cfg)
        assert (who.username, who.membership, who.via) == ("张三", "pro", "cloud")
        cred = service.read_credential(cfg)
        assert cred["session_token"] == "web-session" and cred["username"] == "张三"
        assert service.display_name(cfg) == "张三本名"
        assert service.shown_name(cfg=cfg) == "张三本名"
        assert service.can_see_price(cfg), "pro 能看价"
        assert not service.can_admin(cfg)
    assert context.current() is None
    assert service.current_identity(cfg).username == "王五", "出了 bind 要放回原样"


def test_bound_caps_and_limits_follow_the_token():
    with context.bind(_ctx(caps_=("kb.edit",), limits_=(limits.CONFIRMED_ONLY,))):
        assert caps.has(caps.KB_EDIT)
        assert not caps.has(caps.KB_REVIEW)
        assert limits.confirmed_only()
    with context.bind(_ctx("李四", "basic", caps_=None)):
        assert not caps.has(caps.KB_EDIT)
        assert not service.can_see_price()


def test_bound_basic_cannot_see_prices():
    with context.bind(_ctx("赵六", "basic")):
        assert not service.can_see_price()


def test_bound_actor_is_account_at_web():
    with context.bind(_ctx()):
        assert changelog.actor_name() == "张三@网页"
    with context.bind(context.RequestContext(identity=_ctx().identity, actor="张三@某处")):
        assert changelog.actor_name() == "张三@某处"


def test_bound_files_go_under_web_users_and_differ_per_person(monkeypatch):
    _real_todo_path(monkeypatch)
    from bll.config import data_path

    users = Path(data_path(*context.USERS_DIR))
    with context.bind(_ctx("张三")):
        a_sessions, a_todos = session_files._path(), local_store.path()
    with context.bind(_ctx("李四")):
        b_sessions, b_todos = session_files._path(), local_store.path()
    for p in (a_sessions, a_todos, b_sessions, b_todos):
        assert users in p.parents
    assert a_sessions.parent != b_sessions.parent
    assert a_todos.name == local_store.FILE_NAME


def test_bound_cloud_identity_passes_the_company_db_gate():
    from bll.store import db

    with context.bind(_ctx()):
        assert db.company_db_login_gate({"engine": "mysql"}) == ""


def test_bound_todos_round_trip_per_person(monkeypatch):
    _real_todo_path(monkeypatch)
    with context.bind(_ctx("张三")):
        context.make_user_dir()          # 网页服务端登录时建；local_store 自己不建目录（同 data_root 那条口径）
        local_store.add("张三的待办")
        mine = [t.title for t in local_store.load()]
    with context.bind(_ctx("李四")):
        context.make_user_dir()
        theirs = [t.title for t in local_store.load()]
    assert "张三的待办" in mine
    assert "张三的待办" not in theirs


def test_make_user_dir_never_creates_a_missing_data_root(monkeypatch, tmp_path):
    import bll.config as cfg_mod

    missing = tmp_path / "不存在的数据盘"
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: missing)
    with context.bind(_ctx()):
        try:
            context.make_user_dir()
        except FileNotFoundError:
            pass
        else:
            raise AssertionError("数据盘根不在时不许建")
    assert not missing.exists()


def test_user_slug_is_filesystem_safe_and_distinct():
    a = context.user_slug("jxqc", "张三")
    b = context.user_slug("jxqc", "张 三")
    c = context.user_slug("jxqc", "a/b\\c:d|e")
    assert a != b
    for s in (a, b, c):
        assert all(ch.isalnum() or ch in "_.-" for ch in s), s


# ================================================================ 不串

def test_two_threads_each_see_their_own_context():
    seen: dict = {}
    barrier = threading.Barrier(2)

    def work(name: str):
        with context.bind(_ctx(name)):
            barrier.wait()
            seen[name] = service.current_identity().username

    threads = [threading.Thread(target=work, args=(n,)) for n in ("张三", "李四")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert seen == {"张三": "张三", "李四": "李四"}


def test_a_plain_thread_does_not_inherit_but_copy_context_does():
    got: dict = {}
    with context.bind(_ctx("张三")):
        plain = threading.Thread(target=lambda: got.__setitem__("plain", context.current()))
        plain.start()
        plain.join(5)
        carried = contextvars.copy_context()
        worker = threading.Thread(target=lambda: carried.run(
            lambda: got.__setitem__("carried", context.current())))
        worker.start()
        worker.join(5)
    assert got["plain"] is None, "没绑的线程走原路"
    assert got["carried"] is not None and got["carried"].username == "张三"


# ================================================================ 只用标准库

def test_context_module_imports_only_the_standard_library():
    """销售端服务器拷一份 bll/ 快照在自己的环境里 import：这里顶层只许标准库。"""
    tree = ast.parse((ROOT / "bll" / "context.py").read_text(encoding="utf-8"))
    allowed = {"__future__", "hashlib", "re", "contextlib", "contextvars", "dataclasses", "pathlib", "typing"}
    top = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            top.add((node.module or "").split(".")[0])
    assert top <= allowed, f"顶层多了：{sorted(top - allowed)}"
