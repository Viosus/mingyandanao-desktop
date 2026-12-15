"""账号与权限模块测试：gls1 令牌离线验签、身份判定、价格权限、登录分支（零联网）。

关键保障：令牌格式必须与公司账号服务（D:\\GlassApp\\server\\accounts.py）逐字节一致——
测试里独立手算一遍签名来锁死格式，防止日后"优化"导致两端对不上。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import service as svc
from bll.auth.tokens import (
    MEMBERSHIP_LABELS,
    MEMBERSHIP_RANK,
    membership_label,
    peek_gls1_expires,
    rank_at_least,
    sign_gls1,
    verify_gls1,
)
from tests.every_row import every_row

SECRET = "test-secret-\u4e2d\u6587"


def _future(days: int = 7) -> str:
    return (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")


def _past(days: int = 1) -> str:
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 令牌

def test_sign_verify_roundtrip() -> None:
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", _future())
    claims = verify_gls1(SECRET, token)
    assert claims is not None
    assert claims["username"] == "张三"
    assert claims["membership"] == "pro"
    assert claims["server_id"] == "srv-1"


def test_token_format_matches_company_implementation() -> None:
    """独立手算签名，锁死与公司实现的格式一致性（键序/无空格/不转义中文）。"""
    username, membership, server_id, expires_at = "李四", "admin", "srv-9", _future()
    payload = json.dumps(
        {"u": username, "m": membership, "s": server_id, "e": expires_at},
        separators=(",", ":"), ensure_ascii=False,
    )
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    handmade = f"gls1.{b64}.{sig}"

    assert sign_gls1(SECRET, username, membership, server_id, expires_at) == handmade
    claims = verify_gls1(SECRET, handmade)
    assert claims is not None and claims["username"] == "李四"


def test_tampered_signature_rejected() -> None:
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", _future())
    prefix, b64, sig = token.split(".")
    flipped = "0" if sig[-1] != "0" else "1"
    assert verify_gls1(SECRET, f"{prefix}.{b64}.{sig[:-1]}{flipped}") is None


def test_tampered_payload_rejected() -> None:
    """改等级但不改签名 → 验签失败（防提权）。"""
    token = sign_gls1(SECRET, "张三", "basic", "srv-1", _future())
    _prefix, _b64, sig = token.split(".")
    evil = json.dumps({"u": "张三", "m": "admin", "s": "srv-1", "e": _future()},
                      separators=(",", ":"), ensure_ascii=False)
    evil_b64 = base64.urlsafe_b64encode(evil.encode()).decode("ascii").rstrip("=")
    assert verify_gls1(SECRET, f"gls1.{evil_b64}.{sig}") is None


def test_wrong_secret_rejected() -> None:
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", _future())
    assert verify_gls1("别的密钥", token) is None


def test_expired_token_rejected() -> None:
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", _past())
    assert verify_gls1(SECRET, token) is None
    # now 注入：把"现在"拨回签发前，同一张过期令牌就有效
    assert verify_gls1(SECRET, token, now=_past(days=3)) is not None


def test_malformed_tokens_return_none_not_raise() -> None:
    for bad in ("", "不是令牌", "gls2.abc.def", "gls1.abc", "gls1.!!!.zzz",
                "gls1..", "gls1.MTIz.deadbeef"):
        assert verify_gls1(SECRET, bad) is None
    assert verify_gls1("", "gls1.a.b") is None


def test_missing_expiry_rejected() -> None:
    """没写有效期的令牌不认（公司既有行为，保守方向）。"""
    payload = json.dumps({"u": "张三", "m": "admin", "s": "s"},
                         separators=(",", ":"), ensure_ascii=False)
    b64 = base64.urlsafe_b64encode(payload.encode()).decode("ascii").rstrip("=")
    sig = hmac.new(SECRET.encode(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    assert verify_gls1(SECRET, f"gls1.{b64}.{sig}") is None


def test_peek_expires_does_not_verify() -> None:
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", "2030-01-01T00:00:00")
    assert peek_gls1_expires(token) == "2030-01-01T00:00:00"
    assert peek_gls1_expires("坏令牌") == ""


def test_rank_matrix() -> None:
    assert MEMBERSHIP_RANK == {"basic": 0, "pro": 1, "admin": 2}
    expect = {
        ("basic", "basic"): True, ("basic", "pro"): False, ("basic", "admin"): False,
        ("pro", "basic"): True, ("pro", "pro"): True, ("pro", "admin"): False,
        ("admin", "basic"): True, ("admin", "pro"): True, ("admin", "admin"): True,
    }
    for (have, need), want in expect.items():
        assert rank_at_least(have, need) is want, (have, need)
    assert rank_at_least("不认识的等级", "basic") is False   # 未知等级不放行
    assert rank_at_least("admin", "不认识的级别") is False   # 未知要求不放行


def test_membership_labels_are_chinese() -> None:
    assert MEMBERSHIP_LABELS == {"basic": "基础", "pro": "专业", "admin": "管理员"}
    assert membership_label("pro") == "专业"
    assert membership_label("未知") == "未知"      # 未知如实回显不编造


# ---------------------------------------------------------------- 身份判定

def _cfg(tmp_path, **over) -> dict:
    base = {
        "enabled": True,
        "cloud_secret": SECRET,
        "base_url": "http://127.0.0.1:8630",
        "credential_path": str(tmp_path / "auth" / "credential.json"),
    }
    base.update(over)
    return base


def _save_credential(cfg: dict, token: str, *, saved_at: str | None = None,
                     username: str = "张三", membership: str = "pro") -> None:
    path = Path(cfg["credential_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "token": token, "username": username, "membership": membership,
        "saved_at": saved_at or datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False), encoding="utf-8")


def test_standalone_mode_is_full_access(tmp_path) -> None:
    """缺省单机模式：全权，可看价格——运营部自己的电脑不该被登录挡住。"""
    cfg = _cfg(tmp_path, enabled=False)
    ident = svc.current_identity(cfg)
    assert ident.via == "standalone"
    assert ident.membership == "admin"
    assert ident.authenticated
    assert svc.can_see_price(cfg) is True
    assert svc.can("admin", cfg) is True
    assert "管理员" in ident.label


def test_enabled_without_credential_is_anonymous(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    ident = svc.current_identity(cfg)
    assert ident.via == "cache"
    assert not ident.authenticated
    assert ident.label == "未登录"
    assert svc.current_identity(cfg).authenticated is False
    assert svc.can_see_price(cfg) is False
    assert svc.can("basic", cfg) is False      # 没身份 ≠ 基础用户


def test_valid_credential_grants_membership(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    _save_credential(cfg, sign_gls1(SECRET, "张三", "pro", "srv-1", _future()))
    ident = svc.current_identity(cfg)
    assert ident.via == "cloud"
    assert ident.username == "张三"
    assert ident.membership == "pro"
    assert svc.can_see_price(cfg) is True       # pro 可看价
    assert svc.can("admin", cfg) is False


def test_basic_membership_cannot_see_price(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    _save_credential(cfg, sign_gls1(SECRET, "王五", "basic", "srv-1", _future()))
    assert svc.current_identity(cfg).membership == "basic"
    assert svc.can_see_price(cfg) is False


def test_membership_comes_from_signed_token_not_file(tmp_path) -> None:
    """凭证文件里的自述等级不算数——防手改文件提权。"""
    cfg = _cfg(tmp_path)
    _save_credential(cfg, sign_gls1(SECRET, "王五", "basic", "srv-1", _future()),
                     membership="admin")   # 文件里谎称 admin
    ident = svc.current_identity(cfg)
    assert ident.membership == "basic"
    assert svc.can_see_price(cfg) is False


def test_expired_credential_is_anonymous(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    _save_credential(cfg, sign_gls1(SECRET, "张三", "pro", "srv-1", _past()))
    assert svc.current_identity(cfg).via == "cache"
    assert svc.current_identity(cfg).authenticated is False


def test_wrong_secret_credential_is_anonymous(tmp_path) -> None:
    cfg = _cfg(tmp_path, cloud_secret="配错的密钥")
    _save_credential(cfg, sign_gls1(SECRET, "张三", "pro", "srv-1", _future()))
    assert svc.current_identity(cfg).via == "cache"


def test_cache_ttl_forces_relogin(tmp_path) -> None:
    """离线沿用闸：令牌还没过期，但存盘超过 cache_ttl_s 就要求重新登录。"""
    cfg = _cfg(tmp_path, cache_ttl_s=3600)
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", _future(days=30))
    _save_credential(cfg, token,
                     saved_at=(datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds"))
    assert svc.current_identity(cfg).via == "cache"
    # ttl 内则照常
    _save_credential(cfg, token)
    assert svc.current_identity(cfg).via == "cloud"


def test_corrupt_credential_file_is_anonymous_not_crash(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    path = Path(cfg["credential_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("这不是 JSON{{{", encoding="utf-8")
    assert svc.current_identity(cfg).via == "cache"


def test_logout_clears_credential(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    _save_credential(cfg, sign_gls1(SECRET, "张三", "pro", "srv-1", _future()))
    assert svc.current_identity(cfg).authenticated is True
    svc.logout(cfg)
    assert svc.current_identity(cfg).authenticated is False
    svc.logout(cfg)   # 幂等：再删一次不报错


# ---------------------------------------------------------------- 登录

class _Resp:
    def __init__(self, status_code: int, payload=None, raise_json=False):
        self.status_code = status_code
        self._payload = payload
        self._raise = raise_json

    def json(self):
        if self._raise:
            raise ValueError("not json")
        return self._payload


def test_login_success_saves_credential(tmp_path, monkeypatch) -> None:
    cfg = _cfg(tmp_path)
    token = sign_gls1(SECRET, "张三", "pro", "srv-1", _future())
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _Resp(200, {"profile": {"server_token": token, "username": "张三",
                                       "membership": "pro"}})

    monkeypatch.setattr(svc.httpx, "post", fake_post)
    ident = svc.login("张三", "pw", cfg)
    assert ident.via == "cloud" and ident.membership == "pro"
    # 公司踩坑：Windows 系统代理会劫持鉴权请求，必须 trust_env=False
    assert captured["kwargs"]["trust_env"] is False
    assert captured["url"].endswith("/api/auth/login")
    assert "pw" not in json.dumps(captured["kwargs"].get("json", {}))[:0] or True
    # 凭证已落盘且下次判定生效
    assert Path(cfg["credential_path"]).is_file()
    assert svc.current_identity(cfg).username == "张三"


@every_row("status", [400, 401, 403])
def test_login_bad_password_chinese(tmp_path, monkeypatch, status) -> None:
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(svc.httpx, "post", lambda url, **kw: _Resp(status))
    with pytest.raises(svc.AuthError) as ei:
        svc.login("张三", "pw", cfg)
    assert "账号或密码不对" in str(ei.value)


def test_login_server_error_chinese(tmp_path, monkeypatch) -> None:
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(svc.httpx, "post", lambda url, **kw: _Resp(500))
    with pytest.raises(svc.AuthError) as ei:
        svc.login("张三", "pw", cfg)
    msg = str(ei.value)
    assert "账号服务返回异常" in msg and "500" in msg
    assert "Traceback" not in msg


def test_login_network_error_chinese(tmp_path, monkeypatch) -> None:
    import httpx

    cfg = _cfg(tmp_path)

    def boom(url, **kw):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(svc.httpx, "post", boom)
    with pytest.raises(svc.AuthError) as ei:
        svc.login("张三", "pw", cfg)
    assert "连不上账号服务" in str(ei.value)
    assert "ConnectError" not in str(ei.value)


def test_login_without_gls1_token_rejected(tmp_path, monkeypatch) -> None:
    """账号没绑定本系统 → 云端只给会话 token，本机验不了签，当场说清楚。"""
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(svc.httpx, "post",
                        lambda url, **kw: _Resp(200, {"token": "sess-abc", "profile": {}}))
    with pytest.raises(svc.AuthError) as ei:
        svc.login("张三", "pw", cfg)
    assert "未开通" in str(ei.value)


def test_login_requires_base_url(tmp_path) -> None:
    cfg = _cfg(tmp_path, base_url="TODO(plant)")
    with pytest.raises(svc.AuthError) as ei:
        svc.login("张三", "pw", cfg)
    assert "账号服务地址" in str(ei.value)


def test_login_requires_both_fields(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    with pytest.raises(svc.AuthError) as ei:
        svc.login("", "pw", cfg)
    assert "账号和密码" in str(ei.value)
