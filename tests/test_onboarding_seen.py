"""谁看过新手引导（`bll/onboarding/seen.py`，2026-10-11）。

纯 bll：ui.yaml 落在 conftest 给的临时配置目录（`_isolate_user_config`），数据盘根落临时目录
（`_isolate_data_root`），凭证路径由本文件的 fixture 指到 tmp——开发机数据盘上真有一份 credential.json，
不换掉的话「全新机器」那条会把它当成用过的证据。绝不碰真数据盘。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from bll import config as cfg_mod
from bll.onboarding import seen


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@pytest.fixture(autouse=True)
def _credential_in_tmp(tmp_path, monkeypatch) -> Path:
    from bll.auth import service

    cred = tmp_path / "auth" / "credential.json"
    monkeypatch.setattr(service, "credential_path", lambda cfg=None: cred)
    monkeypatch.setattr(service, "read_credential", lambda cfg=None: _read_json(cred))
    return cred


def _user_yaml() -> Path:
    return cfg_mod.user_config_dir() / "ui.yaml"


def _saved_seen() -> dict:
    data = yaml.safe_load(_user_yaml().read_text(encoding="utf-8")) or {}
    return data["onboarding"]["seen"]


# ================================================================ 看过 / 没看过

def test_seen_roundtrip_is_per_user() -> None:
    assert not seen.is_seen("zhang", "app")
    assert seen.mark_seen("zhang", "app", "format")
    assert seen.mark_seen("zhang", "app")                       # 再记一遍不重复
    assert seen.is_seen("zhang", "app") and seen.is_seen("zhang", "format")
    assert not seen.is_seen("zhang", "check")
    assert not seen.is_seen("li", "app"), "别人的记录一个不动"
    assert seen.mark_seen("li", seen.ALL)
    assert seen.is_seen("li", "anything")
    assert seen.seen_keys("zhang") == {"app", "format"}
    assert _saved_seen() == {"zhang": ["app", "format"], "li": ["*"]}
    assert seen.clear_seen("zhang")
    assert seen.clear_seen("nobody"), "没记录的人清一下也算成"
    assert not seen.is_seen("zhang", "app") and seen.is_seen("li", "app")
    assert _saved_seen() == {"li": ["*"]}


def test_blank_user_counts_as_guest() -> None:
    assert seen.mark_seen("", "app")
    assert seen.is_seen(seen.GUEST, "app") and _saved_seen() == {seen.GUEST: ["app"]}


def test_broken_shapes_do_not_raise() -> None:
    assert seen.is_seen("u", "app", {"onboarding": {"seen": [1, 2]}}) is False
    assert seen.is_seen("u", "app", {"onboarding": {"seen": {"u": "app"}}}) is True
    assert seen.is_seen("u", "app", {"onboarding": {"seen": {"u": 3}}}) is False
    assert seen.is_seen("u", "app", {"onboarding": "nope"}) is False
    assert seen.is_seen("u", "app", {}) is False
    assert seen.seen_keys("u", {"onboarding": {"seen": {"u": ["app", "", None]}}}) == {"app"}


# ================================================================ 没登录时看过的算到账号头上

def test_claim_guest_copies_guest_keys_to_the_account() -> None:
    assert seen.claim_guest("zhang") is False, "没东西可记就不写"
    assert not _user_yaml().is_file()
    seen.mark_seen(seen.GUEST, "app", "home")
    assert seen.claim_guest("") is False and seen.claim_guest(seen.GUEST) is False
    assert seen.claim_guest("zhang") is True
    assert seen.seen_keys("zhang") == {"app", "home"}
    assert seen.seen_keys(seen.GUEST) == {"app", "home"}, "「未登录」名下的照留"
    assert seen.claim_guest("zhang") is False, "已经有了就不再写"
    seen.mark_seen("li", "home")
    assert seen.claim_guest("li") is True and seen.seen_keys("li") == {"home", "app"}


# ================================================================ 老机器 / 新机器

def test_existing_section_means_already_done_and_nothing_is_written() -> None:
    path = _user_yaml()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("theme: light\nonboarding:\n  seen: {}\n", encoding="utf-8")
    before = path.read_bytes()
    assert seen.mark_existing_machine() == ""
    assert path.read_bytes() == before


def test_a_fresh_machine_gets_an_empty_section() -> None:
    assert not _user_yaml().is_file()
    said = seen.mark_existing_machine()
    assert said and "新机器" in said
    assert _user_yaml().is_file() and _saved_seen() == {}
    assert not seen.is_seen("本机", "app") and not seen.is_seen(seen.GUEST, "app")
    assert seen.mark_existing_machine() == "", "跑过一次就不再跑"


@pytest.mark.parametrize("evidence", ["ui.yaml", "erpf.db", "db.yaml", "credential.json"])
def test_each_piece_of_evidence_alone_marks_the_old_users(evidence, _credential_in_tmp) -> None:
    if evidence == "ui.yaml":
        _user_yaml().parent.mkdir(parents=True, exist_ok=True)
        _user_yaml().write_text("theme: light\n", encoding="utf-8")
    elif evidence == "erpf.db":
        p = cfg_mod.data_path("erpf.db")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"not really a database")
    elif evidence == "db.yaml":
        p = cfg_mod.data_path("config", "db.yaml")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("database:\n  engine: mysql\n", encoding="utf-8")
    else:
        _credential_in_tmp.parent.mkdir(parents=True, exist_ok=True)
        _credential_in_tmp.write_text(json.dumps({"username": "zhang"}), encoding="utf-8")

    said = seen.mark_existing_machine()
    assert said and "老机器" in said and evidence in said, said
    saved = _saved_seen()
    assert saved["本机"] == ["*"] and saved[seen.GUEST] == ["*"]
    assert seen.is_seen("本机", "app") and seen.is_seen(seen.GUEST, "format")
    if evidence == "credential.json":
        assert saved["zhang"] == ["*"] and seen.is_seen("zhang", "app")
    else:
        assert "zhang" not in saved and not seen.is_seen("zhang", "app")
    if evidence == "ui.yaml":
        data = yaml.safe_load(_user_yaml().read_text(encoding="utf-8"))
        assert data["theme"] == "light", "人自己那份配置一格不动"
    assert seen.mark_existing_machine() == "", "跑过一次就不再跑"


def test_marking_never_raises(monkeypatch) -> None:
    monkeypatch.setattr(seen, "_user_file_has_section", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert seen.mark_existing_machine() == ""


# ================================================================ 现在是谁

def test_current_user_follows_identity(monkeypatch) -> None:
    from bll.auth import service

    def _who(identity):
        monkeypatch.setattr(service, "current_identity", lambda cfg=None: identity)
        return seen.current_user()

    assert _who(service.Identity(username="zhang", membership="pro", via="cache")) == seen.GUEST
    assert _who(service.Identity(username=service.STANDALONE_USERNAME, membership="admin",
                                 via="standalone")) == "本机"
    assert _who(service.Identity(username="zhang", membership="pro", via="cloud")) == "zhang"
    assert _who(service.Identity(username="  ", membership="pro", via="cloud")) == seen.GUEST
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: (_ for _ in ()).throw(OSError("x")))
    assert seen.current_user() == seen.GUEST
