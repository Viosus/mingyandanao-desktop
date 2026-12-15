# -*- coding: utf-8 -*-
"""网页版两家进程互相隔开（2026-11-09 安全评估 B9）：单元写法与备份打包不顺着链接走出去。

单元在服务器上真起过、在每个进程自己的挂载视图里验过（《账号系统上线_管理员落地》第 14 节）；
这里钉住仓库那两份单元别退回去、加一家厂时 port.env 那一行别漏。
"""
from __future__ import annotations

import io
import re
import tarfile
from pathlib import Path

import pytest
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "web" / "deploy"


def _companies_in_map() -> list[str]:
    text = (DEPLOY / "nginx_brain_web_map.conf").read_text(encoding="utf-8")
    return [sid for sid in re.findall(r"^\s*([a-z][a-z0-9_]*)\s+\d+;", text, re.M) if sid != "default"]


@every_row("unit", ["brain-web@.service", "brain-web-backup@.service"])
def test_both_units_see_only_their_own_company(unit):
    text = (DEPLOY / unit).read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert "ProtectSystem=strict" in lines
    assert "TemporaryFileSystem=/opt/erpf/private:ro /opt/brain-web/data:ro" in lines
    assert "BindReadOnlyPaths=/opt/erpf/private/%i /opt/erpf/private/llm.yaml" in lines
    assert "BindPaths=/opt/brain-web/data/%i" in lines
    assert not any(line.startswith("ProtectSystem=full") for line in lines)


def test_every_company_in_the_nginx_map_has_its_port_file_bound():
    """登录交会话要读别家的 web/port.env：map 里有的那一家，单元里漏了它，交会话就静默找不到它。"""
    text = (DEPLOY / "brain-web@.service").read_text(encoding="utf-8")
    companies = _companies_in_map()
    assert companies, "nginx 那份 map 里没认出公司"
    for sid in companies:
        assert f"-/opt/brain-web/data/{sid}/web/port.env" in text, sid


def test_publish_keeps_both_units_in_sync():
    text = (DEPLOY / "publish_web.sh").read_text(encoding="utf-8")
    assert "for unit in brain-web@.service brain-web-backup@.service" in text


def _names(blob: bytes) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        return tar.getnames()


def _symlink_or_skip(link: Path, target: Path, *, is_dir: bool) -> None:
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("这台机器建不了符号链接（Windows 要开发者模式或管理员）")


def test_backup_refuses_a_symlinked_users_root(tmp_path):
    from web.server.backup import build_archive

    secret = tmp_path / "other_company_private"
    secret.mkdir()
    (secret / "db.yaml").write_text("password: x", encoding="utf-8")
    root = tmp_path / "data" / "web"
    root.mkdir(parents=True)
    _symlink_or_skip(root / "users", secret, is_dir=True)
    _blob, n = build_archive(tmp_path / "data")
    assert n == 0


def test_backup_skips_files_that_resolve_outside_users(tmp_path):
    from web.server.backup import build_archive

    users = tmp_path / "data" / "web" / "users" / "u1"
    users.mkdir(parents=True)
    (users / "prefs.json").write_text("{}", encoding="utf-8")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "db.yaml").write_text("password: x", encoding="utf-8")
    _symlink_or_skip(users / "linked", outside, is_dir=True)
    blob, n = build_archive(tmp_path / "data")
    names = _names(blob)
    assert "web/users/u1/prefs.json" in names
    assert not any("db.yaml" in name for name in names)
