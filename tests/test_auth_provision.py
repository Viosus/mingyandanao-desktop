# -*- coding: utf-8 -*-
"""账号配置本身也走下发（2026-09-12「上线账号系统」的鸡生蛋那一步）的护栏。

这一份比 llm/db/oss 三份更要命：**它决定「谁算登录成功」**。所以本文件锁的是拒收规则，
以及「一次登录取回四份配置」那条路上的顺序与失败处理。

零联网：httpx.MockTransport 模拟云端。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth.auth_provision import validate_auth_yaml  # noqa: E402
from bll.auth.provision import login_and_provision  # noqa: E402

_SECRET = "company-secret-not-real"
_BASE = "http://106.15.230.133"


def _sign(secret: str, username: str, membership: str, server_id: str,
          expires_at: str | None = None) -> str:
    """造一个令牌。

    直接用 `tokens.sign_gls1`，**不是自证**：令牌的字节格式另有一条用例锁着
    （`tests/test_auth.py:58-67` 手工拼 payload、手算 HMAC 再与 `sign_gls1` 比），
    那一条才是格式的金标准。这里要验的是「下发的密钥能不能验过这个令牌」，
    在本文件里重抄一遍签名算法只会多一处会漂的副本。
    """
    from bll.auth.tokens import sign_gls1

    if expires_at is None:
        expires_at = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
    return sign_gls1(secret, username, membership, server_id, expires_at)


def _auth_yaml(**over) -> str:
    cfg = {"enabled": True, "server_id": "jxqc", "cloud_secret": _SECRET,
           "base_url": _BASE, "cache_ttl_s": 604800, "timeout_s": 10}
    cfg.update(over)
    lines = []
    for k, v in cfg.items():
        if v is None:
            continue
        lines.append(f"{k}: {'true' if v is True else 'false' if v is False else v}")
    return "\n".join(lines) + "\n"


# ================================================================ 拒收规则

def test_a_real_config_is_accepted():
    cfg, why = validate_auth_yaml(_auth_yaml())
    assert cfg is not None and why == ""


@pytest.mark.parametrize("text", ["不是配置", "[1, 2, 3]", ": : :"])
def test_junk_is_refused(text):
    cfg, why = validate_auth_yaml(text)
    assert cfg is None and why


def test_enabled_false_is_refused_and_the_reason_says_why_it_matters():
    """**这条拒收是承重的**：`enabled: false` = 单机模式 = 全员 admin = 价格财务全开。

    文案里必须说出这个后果，否则以后有人觉得「太严了，放宽点」就开了个洞。
    """
    cfg, why = validate_auth_yaml(_auth_yaml(enabled=False))
    assert cfg is None
    assert "管理员" in why and ("单价" in why or "价格" in why)


def test_a_config_without_server_id_is_refused():
    """没有公司标识，客户端就认不出自己被配错了公司——那正是这一轮要闭的环。"""
    cfg, why = validate_auth_yaml(_auth_yaml(server_id=""))
    assert cfg is None and "公司" in why


@pytest.mark.parametrize("secret", ["", "TODO(plant)", "TODO"])
def test_a_placeholder_secret_is_refused(secret):
    cfg, why = validate_auth_yaml(_auth_yaml(cloud_secret=secret))
    assert cfg is None and "cloud_secret" in why


@pytest.mark.parametrize("key", ["maintenance", "credential_path"])
def test_local_only_keys_are_refused(key):
    """服务器不该有替客户端换维护口令、或指挥它往任意路径写文件的权。"""
    cfg, why = validate_auth_yaml(_auth_yaml() + f"{key}: something\n")
    assert cfg is None and key in why


def test_a_base_url_outside_the_allowlist_is_refused():
    cfg, why = validate_auth_yaml(_auth_yaml(base_url="http://evil.example.com"))
    assert cfg is None and "名单" in why


def test_the_allowlist_is_in_code_not_in_the_config():
    """配置可改的白名单等于没有白名单（同 db_provision / llm_provision 的口径）。"""
    import bll.auth.auth_provision as mod

    assert mod._ALLOWED_HOSTS and isinstance(mod._ALLOWED_HOSTS, tuple)   # noqa: SLF001
    # 后缀名单**故意留空**：绝不预填一个我们并不拥有的域名后缀
    assert mod._ALLOWED_HOST_SUFFIXES == ()                               # noqa: SLF001


@pytest.mark.parametrize("ttl", [0, -1, "很久", None])
def test_a_cache_ttl_that_disables_the_gate_is_refused(ttl):
    """`cache_ttl_s: 0` 是**哨兵值**：`service._cache_still_valid` 见到 <= 0 就直接放行。

    服务器下发一个 0，「至少每 N 天回连一次账号服务」就在所有客户端上静默关掉，
    此后只剩令牌自身的有效期——账号被停用、人离职之后，那台机器还能离线用满整个周期。
    本机自己填 0 仍然允许（人对自己机器的选择），这里管的是「服务器能不能替所有人决定」。
    """
    text = _auth_yaml() + f"cache_ttl_s: {'' if ttl is None else ttl}\n"
    cfg, why = validate_auth_yaml(text)
    assert cfg is None and ("闸门" in why or "数字" in why)


def test_a_cache_ttl_beyond_the_hard_cap_is_refused():
    cfg, why = validate_auth_yaml(_auth_yaml(cache_ttl_s=99 * 24 * 3600))
    assert cfg is None and "上限" in why


def test_a_sane_cache_ttl_is_accepted():
    cfg, why = validate_auth_yaml(_auth_yaml(cache_ttl_s=3 * 24 * 3600))
    assert cfg is not None and why == ""


# ================================================================ 一次登录，四份配置

@pytest.fixture
def home(tmp_path, monkeypatch):
    """把可写配置目录与凭证路径都指到 tmp_path，绝不碰开发机。"""
    import bll.auth.service as service
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": _BASE, "timeout_s": 5,
                                 "cloud_secret": _SECRET, "server_id": "jxqc",
                                 "credential_path": str(tmp_path / "credential.json")})
    return tmp_path


def _bundle_transport(*, auth_text=None, gls1=None, missing=(), status=None, company_text=None):
    """一个会发令牌、也会给那几份配置的假服务器（`company_text` 给了才有本厂资料那一份）。"""
    if auth_text is None:
        auth_text = _auth_yaml()
    if gls1 is None:
        gls1 = _sign(_SECRET, "张三", "admin", "jxqc")
    seen: list[str] = []
    bodies = {"/erpf-private/auth.yaml": auth_text,
              "/erpf-private/db.yaml": "engine: mysql\nhost: h\n",
              "/erpf-private/oss.yaml": "enabled: true\n",
              "/erpf-private/llm.yaml": "text: {}\n"}
    if company_text is not None:
        bodies["/erpf-private/company.yaml"] = company_text

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append(path)
        if path == "/api/auth/login":
            return httpx.Response(200, json={"token": "s" * 40, "profile": {"server_token": gls1}})
        if path in bodies:
            if path in missing:
                return httpx.Response(404)
            if status is not None and path != "/erpf-private/auth.yaml":
                return httpx.Response(status)
            return httpx.Response(200, text=bodies[path])
        return httpx.Response(404)

    return httpx.MockTransport(handler), seen


def test_one_login_fetches_the_whole_bundle_and_keeps_the_session(home, monkeypatch):
    """一次登录取回四份，并把会话令牌留在凭证里（「刷新配置」不必再输密码）。"""
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    monkeypatch.setattr("bll.auth.oss_provision.validate_oss_yaml", lambda t: ({"enabled": True}, ""))
    monkeypatch.setattr("bll.auth.llm_provision.validate_llm_yaml", lambda t: ({"text": {}}, ""))
    transport, seen = _bundle_transport()

    ok, lines, sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok and sid == "jxqc"
    assert seen[0] == "/api/auth/login"
    assert seen[1] == "/erpf-private/auth.yaml", "auth.yaml 必须第一个取——后面三份靠它验公司"
    assert "/api/auth/logout" not in seen, "会话要留着给「刷新配置」用，不该登出"
    for name in ("auth.yaml", "db.yaml", "oss.yaml", "llm.yaml"):
        assert (home / "config" / name).is_file(), f"{name} 没落盘"
    cred = json.loads((home / "credential.json").read_text(encoding="utf-8"))
    assert cred["session_token"] == "s" * 40 and cred["server_id"] == "jxqc"
    assert lines[0].startswith("账号：")


def test_a_secret_that_cannot_verify_the_token_lands_nothing(home):
    """下发的密钥验不过刚拿到的令牌 = 服务器上把别家的配置放错了目录 → **一个字不落盘**。"""
    transport, _seen = _bundle_transport(auth_text=_auth_yaml(cloud_secret="另一家的密钥"))
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert not ok
    assert any("对不上" in line for line in lines)
    assert not (home / "config").exists() or not list((home / "config").glob("*.yaml"))
    assert not (home / "credential.json").exists()


def test_a_config_for_another_company_lands_nothing(home):
    """令牌属于 A 公司、下发的配置写着 B 公司 → 拒收（这台机器被配错了公司）。"""
    other = _sign(_SECRET, "李四", "pro", "另一家")
    transport, _seen = _bundle_transport(gls1=other)
    ok, lines, _sid = login_and_provision("li4", "pw", transport=transport)
    assert not ok and any("公司" in line for line in lines)
    assert not (home / "credential.json").exists()


def test_without_auth_yaml_the_rest_is_not_even_tried(home):
    """auth.yaml 取不到就停：后面三份「是不是本公司那一份」没法确认。"""
    transport, seen = _bundle_transport(missing=("/erpf-private/auth.yaml",))
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert not ok and any("绑定公司" in line for line in lines)
    assert not any("联系管理员" in line for line in lines)        # 2026-09-28 铁律 12：只说原因
    assert "/erpf-private/db.yaml" not in seen


def test_one_missing_piece_does_not_sink_the_others(home, monkeypatch):
    """db.yaml 没有，不该把 oss / llm 也拖黄——但**必须逐行说清哪一份没取到**（铁律 3）。"""
    monkeypatch.setattr("bll.auth.oss_provision.validate_oss_yaml", lambda t: ({"enabled": True}, ""))
    monkeypatch.setattr("bll.auth.llm_provision.validate_llm_yaml", lambda t: ({"text": {}}, ""))
    transport, _seen = _bundle_transport(missing=("/erpf-private/db.yaml",))
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok
    assert any("公司数据库" in line and "还没有这一份" in line for line in lines)
    assert not any("联系管理员" in line for line in lines)        # 2026-09-28 铁律 12：只说原因
    assert (home / "config" / "oss.yaml").is_file()


def test_bad_password_says_so_and_writes_nothing(home):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={})           # 服务器没给原因 → 用泛泛那句

    ok, lines, _sid = login_and_provision("zhang3", "bad",
                                          transport=httpx.MockTransport(handler))
    assert not ok and "账号或密码不对" in lines[0]
    assert not (home / "credential.json").exists()


# ================================================================ 本厂资料（2026-09-28）
# 用户：「这个软件不只是给锦绣前程用的」→ 印在单据上的厂名、地址、收款户头与合同话术按公司下发，
# 登录时与另外几份一起取回（bll/company.py）。

_COMPANY = 'server_id: "jxqc"\nname: "某某玻璃科技有限公司"\nbank_account: "6222 0000 1111 2222"\n'


@pytest.fixture
def quiet_validators(monkeypatch):
    """db / oss / llm 三份用假内容，校验器放行（它们各自的拒收规则另有用例）。"""
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    monkeypatch.setattr("bll.auth.oss_provision.validate_oss_yaml", lambda t: ({"enabled": True}, ""))
    monkeypatch.setattr("bll.auth.llm_provision.validate_llm_yaml", lambda t: ({"text": {}}, ""))


def test_the_company_profile_comes_down_with_the_login(home, quiet_validators):
    transport, seen = _bundle_transport(company_text=_COMPANY)
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok
    assert "/erpf-private/company.yaml" in seen
    assert seen.index("/erpf-private/company.yaml") > seen.index("/erpf-private/auth.yaml")
    assert (home / "config" / "company.yaml").read_text(encoding="utf-8") == _COMPANY
    assert any(line.startswith("本厂资料：已取回") for line in lines)


def test_a_profile_for_another_company_is_refused_but_the_rest_still_lands(home, quiet_validators):
    """本厂资料写着别家的公司标识 → 这一份拒收（把别家的收款账号印在合同上比空着严重得多），
    另外几份照常落盘，并逐行说清。"""
    transport, _seen = _bundle_transport(company_text=_COMPANY.replace("jxqc", "另一家"))
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok
    assert not (home / "config" / "company.yaml").exists()
    assert (home / "config" / "db.yaml").is_file()
    said = next(line for line in lines if line.startswith("本厂资料："))
    assert "另一家" in said and "拒收" in said


def test_a_server_without_the_profile_still_logs_in(home, quiet_validators):
    """服务器上还没给这家放本厂资料：照常登录，只多一行「还没有」。"""
    transport, _seen = _bundle_transport()
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok
    assert any(line.startswith("本厂资料：") and "还没有" in line for line in lines)
    assert not (home / "config" / "company.yaml").exists()


def test_an_unquoted_account_number_is_refused(home, quiet_validators):
    """账号不加引号，YAML 会把开头的 0 吃掉——印出去就是错的号。整份拒收并说清要加引号。"""
    text = 'name: "某某玻璃科技有限公司"\nbank_account: 0100640161460\n'
    transport, _seen = _bundle_transport(company_text=text)
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok
    assert not (home / "config" / "company.yaml").exists()
    assert any(line.startswith("本厂资料：") and "引号" in line for line in lines)


# ================================================================ 写入护栏没被放宽

def test_auth_yaml_still_cannot_be_written_by_the_program():
    """`_save_yaml("auth")` 仍然拒绝——落盘只许经 `install_private_file` 那一条路。"""
    from bll.config import _save_yaml  # noqa: PLC2701

    with pytest.raises(PermissionError):
        _save_yaml("auth", {"enabled": True})
