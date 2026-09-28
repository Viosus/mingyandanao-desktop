"""「分明已经登录了，却说这台机器没登录过」（2026-09-18 用户在别的电脑上报的）。

查下来是这么回事：`current_identity` 里**只有单机那一条分支不带 `why_not`**
（其余每一条都带原因），于是 `company_db_login_gate` 只能退回一句通用的
「这台机器还没登录过公司账号」——**而单机那条路根本不看凭据文件**，
登录过的人和没登录过的人看到的是同一句话。对前者来说那就是假话（铁律 6）。

分得出来：登录成功会留下 `<data_root>/auth/credential.json`，而「启用公司账号」
写在**另一份**文件 `<data_root>/config/auth.yaml` 里（登录那一步下发）。
两份都看一眼就知道卡在哪一步，路径还要点名写出来——这类问题最后都是靠
「到底找的是哪个目录」定位的。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _standalone_cfg(tmp_path: Path) -> dict:
    """一份「没启用公司账号」的配置（= 单机模式），凭据指到 tmp。"""
    return {"enabled": False, "credential_path": str(tmp_path / "auth" / "credential.json")}


def _point_config_dir(monkeypatch, tmp_path: Path) -> Path:
    """把数据盘配置目录指到 tmp，免得用例去读这台开发机的真配置。"""
    import bll.config as cfg

    where = tmp_path / "config"
    where.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(cfg, "user_config_dir", lambda: where)
    monkeypatch.setattr(cfg, "data_root", lambda: tmp_path)
    return where


def test_a_machine_that_did_log_in_is_not_told_it_never_did(tmp_path, monkeypatch) -> None:
    """凭据在 = 这台机器**登录过**。那就不能说「还没登录过」。"""
    from bll.auth.service import standalone_diagnosis

    _point_config_dir(monkeypatch, tmp_path)
    cred = tmp_path / "auth" / "credential.json"
    cred.parent.mkdir(parents=True, exist_ok=True)
    cred.write_text('{"token": "gls1.whatever"}', encoding="utf-8")

    said = standalone_diagnosis(_standalone_cfg(tmp_path))
    assert "登录过" in said
    assert "还没登录过" not in said, "对着一台登录过的机器说这句，就是假话"
    assert str(cred) in said, "凭据在哪儿要点名"
    assert "auth.yaml" in said, "缺的是哪一份配置也要点名"
    assert "data_root" in said, "最常见的原因要说出来（换机换盘 data_root 没跟着改）"


def test_a_machine_that_never_logged_in_is_told_plainly(tmp_path, monkeypatch) -> None:
    from bll.auth.service import standalone_diagnosis

    _point_config_dir(monkeypatch, tmp_path)
    said = standalone_diagnosis(_standalone_cfg(tmp_path))
    assert "还没登录过" in said
    assert "设置页" not in said, "2026-09-28 铁律 12：只说原因，不指路"


def test_it_says_nothing_when_the_account_system_is_on(tmp_path) -> None:
    """启用了账号系统就不是单机模式，这条诊断不该插嘴。"""
    from bll.auth.service import standalone_diagnosis

    assert standalone_diagnosis({"enabled": True, "cloud_secret": "x"}) == ""


def test_the_db_gate_passes_the_real_reason_through(tmp_path, monkeypatch) -> None:
    """闸门上那句话是人最常看到的（顶栏、底栏、各页面挡住的地方），要带上诊断。"""
    import bll.store.db as db
    from bll.auth.service import Identity

    _point_config_dir(monkeypatch, tmp_path)
    cred = tmp_path / "auth" / "credential.json"
    cred.parent.mkdir(parents=True, exist_ok=True)
    cred.write_text("{}", encoding="utf-8")

    import bll.auth.service as svc

    monkeypatch.setattr(svc, "current_identity",
                        lambda *a, **k: Identity(username="本机", membership="admin",
                                                 via="standalone"))
    monkeypatch.setattr(svc, "load_auth_config", lambda: _standalone_cfg(tmp_path))
    said = db.company_db_login_gate()
    assert said, "单机模式下仍然不连公司库——这一条没松"
    assert "登录过" in said, said
    assert "要登录之后才能连" in said, "为什么连不了也要说"


def test_a_cloud_identity_is_not_blocked(monkeypatch) -> None:
    """真登录了就放行——这条用例盯着上面那几条别把闸门改坏。"""
    import bll.store.db as db
    import bll.auth.service as svc
    from bll.auth.service import Identity

    monkeypatch.setattr(svc, "current_identity",
                        lambda *a, **k: Identity(username="张三", membership="pro",
                                                 via="cloud", server_id="jxqc"))
    assert db.company_db_login_gate() == ""
