# -*- coding: utf-8 -*-
"""「刷新配置」顺手换一张新令牌（2026-09-29，知识库维护权限按人按公司分发）。

管理员改了谁的权限，那人点一下「刷新配置」就生效——`provision.refresh_provision` 在回连成功之后调
`service.refresh_token`，并在结果里多一行「登录凭证：…」。夹具与假服务器沿用 `test_auth_review_fixes`。
"""

from __future__ import annotations

from bll.auth import service
from bll.auth.provision import refresh_provision
from bll.auth.tokens import sign_gls1
from tests.test_auth_review_fixes import (  # noqa: F401 - home 是夹具
    _SECRET,
    _future,
    _server,
    _stub_other_validators,
    _write_cred,
    home,
)


def test_refresh_also_swaps_the_token(home, monkeypatch):  # noqa: F811
    _stub_other_validators(monkeypatch)
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "basic", "jxqc", _future()))
    calls: list[int] = []

    def fake_refresh(cfg=None, *, transport=None, timeout_s=8.0):
        calls.append(1)
        return True, ""

    monkeypatch.setattr(service, "refresh_token", fake_refresh)
    transport, _seen = _server()
    ok, lines = refresh_provision(transport=transport)
    assert ok and calls == [1]
    assert "登录凭证：已更新。" in lines


def test_a_failed_token_swap_is_said_but_does_not_sink_the_refresh(home, monkeypatch):  # noqa: F811
    _stub_other_validators(monkeypatch)
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "basic", "jxqc", _future()))
    monkeypatch.setattr(service, "refresh_token",
                        lambda cfg=None, *, transport=None, timeout_s=8.0: (False, "连不上账号服务。"))
    transport, _seen = _server()
    ok, lines = refresh_provision(transport=transport)
    assert ok and "登录凭证：连不上账号服务。" in lines
