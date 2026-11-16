# -*- coding: utf-8 -*-
"""同一台电脑先后登录几家公司：本厂资料、工厂能力不许通用（2026-11-15）。

用户：「同一台电脑先后登录不同公司不能通用本厂资料」「后续会有别的公司加入明言大脑」。
钉住的口径：
- 读的时候核公司：本厂资料 / 工厂能力写着别家公司的 `server_id`、而这台电脑现在配的是另一家
  （数据盘上那份 auth.yaml 的 `server_id`），就当没有（`bll.config._for_this_company`）；
  没写公司标识的、没启用账号系统的单机照旧用；
- 换了公司登录、新公司在服务器上又没给某一份（本厂资料、工厂能力、库、云存储、模型）：
  上一家的那份收起来（改名成备份），说「本机那份是上一家公司的，已收起来不再用」，
  不再说「本机仍在用之前取回的那一份」；没换公司的照旧留着那一份；
- 单据上那句缺了哪几格的话，说得出「这台电脑上的本厂资料是另一家公司的，没有用」。
零联网：httpx.MockTransport 模拟云端。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest

from bll.auth.provision import login_and_provision

_SECRET_A = "secret-of-company-a"
_SECRET_B = "secret-of-company-b"
_BASE = "http://106.15.230.133"


def _auth_text(sid: str, secret: str) -> str:
    return (f"enabled: true\nserver_id: {sid}\ncloud_secret: {secret}\nbase_url: {_BASE}\n"
            "cache_ttl_s: 604800\ntimeout_s: 10\n")


def _gls1(secret: str, sid: str, user: str = "张三") -> str:
    from bll.auth.tokens import sign_gls1

    exp = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
    return sign_gls1(secret, user, "admin", sid, exp)


_COMPANY_A = 'server_id: "jxqc"\nname: "甲方玻璃有限公司"\nbank_account: "6222 0000 1111 2222"\n'
_PLANT_A = 'server_id: "jxqc"\nmachines: {}\n'


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """一台登录过 jxqc 的电脑：数据盘上有 jxqc 的 auth / company / plant / db。"""
    import bll.auth.service as service
    import bll.config as config

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    monkeypatch.setattr(config, "user_config_dir", lambda: cfg_dir)
    (cfg_dir / "auth.yaml").write_text(_auth_text("jxqc", _SECRET_A), encoding="utf-8")
    (cfg_dir / "company.yaml").write_text(_COMPANY_A, encoding="utf-8")
    (cfg_dir / "plant.yaml").write_text(_PLANT_A, encoding="utf-8")
    (cfg_dir / "db.yaml").write_text("engine: mysql\nhost: jxqc-host\n", encoding="utf-8")
    state = {"sid": "jxqc"}

    def _auth():
        return {"enabled": True, "base_url": _BASE, "timeout_s": 5, "server_id": state["sid"],
                "cloud_secret": _SECRET_B if state["sid"] == "mzy" else _SECRET_A,
                "credential_path": str(tmp_path / "credential.json")}

    monkeypatch.setattr(service, "load_auth_config", _auth)
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    monkeypatch.setattr("bll.auth.oss_provision.validate_oss_yaml", lambda t: ({"enabled": True}, ""))
    monkeypatch.setattr("bll.auth.llm_provision.validate_llm_yaml", lambda t: ({"text": {}}, ""))
    return cfg_dir, state


def _server(sid: str, secret: str, *, has=("db", "oss", "llm")):
    bodies = {"/erpf-private/auth.yaml": _auth_text(sid, secret)}
    for name in has:
        bodies[f"/erpf-private/{name}.yaml"] = f"engine: mysql\nhost: {sid}-host\n" if name == "db" else "x: 1\n"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/auth/login":
            return httpx.Response(200, json={"token": "s" * 40, "profile": {"server_token": _gls1(secret, sid)}})
        if path in bodies:
            return httpx.Response(200, text=bodies[path])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_switching_company_retires_the_previous_companys_profile(machine):
    cfg_dir, state = machine
    state["sid"] = "mzy"            # 登录时 auth.yaml 最先换成新公司那一份
    ok, lines, sid = login_and_provision("mzytest", "pw", transport=_server("mzy", _SECRET_B))
    assert ok and sid == "mzy"
    assert not (cfg_dir / "company.yaml").exists(), "上一家的本厂资料收起来了"
    assert not (cfg_dir / "plant.yaml").exists()
    assert list(cfg_dir.glob("company.yaml.*.bak")), "收起来是改名成备份，不是删"
    said = next(line for line in lines if line.startswith("本厂资料："))
    assert "上一家公司的" in said and "收起来" in said
    assert "仍在用" not in said
    assert "mzy-host" in (cfg_dir / "db.yaml").read_text(encoding="utf-8"), "新公司给了的照常换上"


def test_switching_company_also_retires_a_database_the_new_company_did_not_send(machine):
    """库口令也一样：新公司没给 db.yaml，绝不接着连上一家的库。"""
    cfg_dir, state = machine
    state["sid"] = "mzy"
    ok, lines, _sid = login_and_provision("mzytest", "pw", transport=_server("mzy", _SECRET_B, has=("oss", "llm")))
    assert ok
    assert not (cfg_dir / "db.yaml").exists()
    said = next(line for line in lines if line.startswith("公司数据库："))
    assert "上一家公司的" in said


def test_same_company_keeps_the_old_profile_when_the_server_has_none(machine):
    cfg_dir, _state = machine
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=_server("jxqc", _SECRET_A))
    assert ok
    assert (cfg_dir / "company.yaml").read_text(encoding="utf-8") == _COMPANY_A
    said = next(line for line in lines if line.startswith("本厂资料："))
    assert "仍在用之前取回的那一份" in said


def test_reading_a_profile_written_for_another_company_gives_nothing(machine):
    from bll.config import load_company_config, load_plant_config

    _cfg_dir, state = machine
    assert load_company_config().get("name") == "甲方玻璃有限公司"
    state["sid"] = "mzy"
    assert load_company_config() == {}, "这台电脑现在配的是 mzy：jxqc 那份本厂资料不用"
    assert load_plant_config() == {}


def test_a_profile_without_a_company_mark_and_standalone_machines_are_unchanged(machine, monkeypatch):
    import bll.auth.service as service
    from bll.config import load_company_config

    cfg_dir, state = machine
    state["sid"] = "mzy"
    (cfg_dir / "company.yaml").write_text('name: "单机手填的厂"\n', encoding="utf-8")
    assert load_company_config().get("name") == "单机手填的厂", "没写公司标识的照旧用"
    (cfg_dir / "company.yaml").write_text(_COMPANY_A, encoding="utf-8")
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": False})
    assert load_company_config().get("name") == "甲方玻璃有限公司", "单机不核公司"


def test_the_document_note_says_the_profile_belongs_to_another_company(machine):
    from bll import company

    _cfg_dir, state = machine
    state["sid"] = "mzy"
    filled = company.Filled()
    values = company.template_values(company.profile(), filled, keys=["company_name", "company_bank_account"])
    assert values["company_name"] == "" and values["company_bank_account"] == ""
    note = filled.note()
    assert "另一家公司的" in note
    assert "甲方玻璃" not in note


def test_the_still_using_line_does_not_claim_a_foreign_file_is_in_use(machine):
    from bll.auth.provision import _still_using_old

    _cfg_dir, state = machine
    state["sid"] = "mzy"
    assert _still_using_old("company.yaml") == "本机那份是另一家公司的，没有用。"
    assert _still_using_old("db.yaml") == "本机仍在用之前取回的那一份。"


def test_refreshing_after_the_account_moved_to_another_company_retires_the_old_ones(machine, tmp_path):
    from bll.auth.provision import refresh_provision

    cfg_dir, state = machine
    (tmp_path / "credential.json").write_text(json.dumps({"session_token": "s" * 40, "server_id": "jxqc",
                                                          "token": _gls1(_SECRET_B, "mzy")}),
                                              encoding="utf-8")
    state["sid"] = "mzy"
    ok, lines = refresh_provision(transport=_server("mzy", _SECRET_B))
    assert ok
    assert not (cfg_dir / "company.yaml").exists()
    assert any(line.startswith("本厂资料：") and "上一家公司的" in line for line in lines)


def test_each_company_reaches_its_own_brain_server(monkeypatch):
    """明言大脑服务器地址跟着按公司下发的 auth.yaml 走（明之言在 /sales-mzy，锦绣前程在 /sales）。"""
    import bll.auth.service as service
    from bll.brain import settings

    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True, "server_id": "mzy",
                                                              "brain_base_url": "http://106.15.230.133/sales-mzy/"})
    assert settings.load_settings().base_url == "https://106.15.230.133/sales-mzy"
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True, "server_id": "jxqc"})
    assert settings.load_settings().base_url == settings.defaults().base_url, "没写就照 brain.yaml"
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True, "brain_base_url": "https://evil.example/x"})
    assert settings.load_settings().base_url == settings.defaults().base_url, "名单外的主机不认"


def test_provisioning_refuses_a_brain_server_outside_the_allowlist():
    from bll.auth.auth_provision import validate_auth_yaml

    base = _auth_text("mzy", _SECRET_B)
    ok, why = validate_auth_yaml(base + 'brain_base_url: "https://evil.example/sales"\n')
    assert ok is None and "brain_base_url" in why
    ok, why = validate_auth_yaml(base + 'brain_base_url: "https://106.15.230.133/sales-mzy"\n')
    assert ok is not None and why == ""
