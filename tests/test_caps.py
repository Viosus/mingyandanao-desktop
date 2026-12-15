# -*- coding: utf-8 -*-
"""知识库与 AI 规则的维护权限：读令牌、判据、换新令牌（2026-09-29，`bll/auth/caps.py`）。

由来：用户「用户需要有可以维护的权限（具体权限需要能分发）」；权限归明之言的账号系统，按「人 + 公司」随 gls1
令牌下发在 `c`（账号服务那边 `D:\\GlassApp\\server\\caps.py`）。拍板：只有 admin 默认有；单机模式同 admin。

锁：
- 令牌有 `c` / 没有 `c` 分得开（老令牌 = None，不等于「空」）；
- 判据：单机全有、未登录全无、admin 全有、老令牌非 admin 全无、否则看 `c`；
- `current_identity` 取的是**签过名的**令牌里的能力，不是凭证文件里的自述；
- 换新令牌：判据与登录逐条相同，验签不过 / 公司对不上 / 会话过期都一个字不动；「刷新配置」顺手换一次。
零联网：取件那条路注入 httpx.MockTransport。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.auth.tokens import sign_gls1, verify_gls1
from tests.every_row import every_row

_SECRET = "company-secret-not-real"
_BASE = "http://106.15.230.133"


def _exp(days: int = 30) -> str:
    return (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 令牌

def test_old_tokens_have_no_caps_and_new_ones_do():
    old = sign_gls1(_SECRET, "zhang3", "pro", "jxqc", _exp())
    assert verify_gls1(_SECRET, old)["caps"] is None
    new = sign_gls1(_SECRET, "zhang3", "pro", "jxqc", _exp(), caps=["kb.edit"])
    assert verify_gls1(_SECRET, new)["caps"] == ("kb.edit",)
    empty = sign_gls1(_SECRET, "zhang3", "pro", "jxqc", _exp(), caps=[])
    assert verify_gls1(_SECRET, empty)["caps"] == ()


# ---------------------------------------------------------------- 判据

@every_row("ident, want", [
    (Identity("本机", "admin", "standalone"), set(caps.CAPS)),
    (Identity("", "basic", "cache"), set()),
    (Identity("boss", "admin", "cloud", "jxqc", caps=None), set(caps.CAPS)),
    (Identity("sales", "pro", "cloud", "jxqc", caps=None), set()),
    (Identity("sales", "basic", "cloud", "jxqc", caps=()), set()),
    (Identity("sales", "basic", "cloud", "jxqc", caps=("kb.edit", "kb.review")), {"kb.edit", "kb.review"}),
])
def test_has_follows_the_agreed_rules(ident, want):
    assert {c for c in caps.CAPS if caps.has(c, ident)} == want
    assert set(caps.granted(ident)) == want


def test_the_denied_sentence_is_a_result_not_a_pointer():
    ok, said = caps.check(caps.KB_EDIT, Identity("sales", "basic", "cloud", "jxqc", caps=()))
    assert not ok and said == "没有「维护知识库」权限"


def test_an_identity_that_cannot_be_read_has_nothing(monkeypatch):
    from bll.auth import service

    def boom(cfg=None):
        raise RuntimeError("认不出")

    monkeypatch.setattr(service, "current_identity", boom)
    assert not caps.has(caps.KB_EDIT)


# ---------------------------------------------------------------- 身份取自签过名的令牌

@pytest.fixture
def home(tmp_path, monkeypatch):
    import bll.auth.service as service

    conf = {"enabled": True, "base_url": _BASE, "timeout_s": 5, "cloud_secret": _SECRET,
            "server_id": "jxqc", "credential_path": str(tmp_path / "credential.json")}
    monkeypatch.setattr(service, "load_auth_config", lambda: dict(conf))
    return tmp_path


def _write_cred(home, token, **extra):
    cred = {"token": token, "session_token": "s" * 40, "username": "sales", "membership": "admin",
            "server_id": "jxqc", "saved_at": datetime.now().isoformat(timespec="seconds"), **extra}
    (home / "credential.json").write_text(json.dumps(cred), encoding="utf-8")


def test_current_identity_reads_caps_from_the_signed_token(home):
    from bll.auth.service import current_identity

    # 凭证文件自述 admin、令牌签的是 basic + kb.edit：以令牌为准
    _write_cred(home, sign_gls1(_SECRET, "sales", "basic", "jxqc", _exp(), caps=["kb.edit"]))
    ident = current_identity()
    assert ident.membership == "basic" and ident.caps == ("kb.edit",)
    assert caps.has(caps.KB_EDIT, ident) and not caps.has(caps.KB_REVIEW, ident)


# ---------------------------------------------------------------- 换新令牌

def _profile_server(token: str | None, status: int = 200):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.headers.get("X-Token") != "s" * 40:
            return httpx.Response(401)
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json={"profile": {"server_token": token or ""}})

    return httpx.MockTransport(handler), seen


def test_refresh_token_swaps_in_the_new_caps(home):
    from bll.auth.service import current_identity, refresh_token

    _write_cred(home, sign_gls1(_SECRET, "sales", "basic", "jxqc", _exp()))
    assert current_identity().caps is None
    new = sign_gls1(_SECRET, "sales", "basic", "jxqc", _exp(), caps=["kb.edit", "rules.edit"])
    transport, seen = _profile_server(new)
    assert refresh_token(transport=transport) == (True, "")
    assert seen == ["/api/auth/profile"]
    assert current_identity().caps == ("kb.edit", "rules.edit")
    cred = json.loads((home / "credential.json").read_text(encoding="utf-8"))
    assert cred["session_token"] == "s" * 40, "会话要留着给下一次换"


@pytest.mark.parametrize("token, status, word", [
    (None, 401, "过期"),
    (sign_gls1("别家的密钥", "sales", "basic", "jxqc", _exp(), caps=["kb.edit"]), 200, "验证不通过"),
    (sign_gls1(_SECRET, "sales", "basic", "另一家", _exp(), caps=["kb.edit"]), 200, "另一家公司"),
    ("", 200, "验证不通过"),
], ids=["expired", "foreign-secret", "other-company", "empty"])   # 令牌里带着收集那一刻的时间，不写 ids 的话
# 用例名跟着秒数变，并行跑时各个 worker 收集到的名单对不上、整轮作废（2026-10-26）
def test_a_failed_refresh_changes_nothing(home, token, status, word):
    from bll.auth.service import refresh_token

    old = sign_gls1(_SECRET, "sales", "basic", "jxqc", _exp())
    _write_cred(home, old)
    before = (home / "credential.json").read_text(encoding="utf-8")
    transport, _seen = _profile_server(token, status)
    ok, said = refresh_token(transport=transport)
    assert not ok and word in said, said
    assert (home / "credential.json").read_text(encoding="utf-8") == before


def test_no_session_means_no_request(home):
    from bll.auth.service import refresh_token

    (home / "credential.json").write_text(json.dumps({"token": "x"}), encoding="utf-8")
    transport = httpx.MockTransport(lambda r: pytest.fail("没有会话就不该敲服务器"))
    ok, said = refresh_token(transport=transport)
    assert not ok and "会话" in said


def test_standalone_does_not_ask(monkeypatch):
    import bll.auth.service as service

    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": False})
    transport = httpx.MockTransport(lambda r: pytest.fail("单机不该敲服务器"))
    assert service.refresh_token(transport=transport) == (False, "")
