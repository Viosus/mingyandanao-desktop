# -*- coding: utf-8 -*-
"""发布链云端一路的守卫（2026-08-31「和明言大脑一样开放网页下载」拍板）。

零联网：只测纯函数（下载页/清单生成）与配置模板完整性、未配置时的如实跳过。
真正的上传（scp）不进测试——那是发版动作，端到端靠发版时的 SHA-256 往返核对。
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import yaml

from tools.publish_release import (LATEST_NAME, MANIFEST_NAME, build_download_page,
                                   build_manifest)

ROOT = Path(__file__).resolve().parents[1]
_NOW = datetime(2026, 8, 31, 12, 0, 0)
_SHA = "ab" * 32

# 产品线约定：纯文字禁 emoji，网页一样管
_EMOJI = re.compile("[\U0001F000-\U0001FAFF✀-➿☀-⛿]")


def test_example_yaml_has_web_release_keys():
    cfg = yaml.safe_load((ROOT / "config" / "paths.example.yaml").read_text(encoding="utf-8"))
    web = cfg.get("web_release")
    assert isinstance(web, dict), "paths.example.yaml 缺 web_release 段"
    for key in ("ssh_target", "remote_dir", "public_url", "ssh_key"):
        assert key in web, f"web_release 缺 {key}"
        assert str(web[key] or "") == "", f"模板里 {key} 必须留空（真值只进真配置）"


def test_download_page_carries_the_facts():
    page = build_download_page("0.4.1", "ERPF-Setup-0.4.1.exe", 73342401, _SHA, _NOW)
    assert "0.4.1" in page
    assert _SHA in page
    assert "69.9 MB" in page          # 73342401 / 1048576
    assert LATEST_NAME in page        # 恒定名下载按钮
    assert "ERPF-Setup-0.4.1.exe" in page
    assert 'charset="utf-8"' in page
    assert "覆盖安装" in page and "不用先卸载" in page
    assert not _EMOJI.search(page), "下载页出现了 emoji/图形记号"


def test_manifest_matches_local_format():
    text = build_manifest("0.4.1", "ERPF-Setup-0.4.1.exe", _SHA, _NOW)
    assert text.startswith("版本：0.4.1\n")
    assert f"SHA-256：{_SHA}" in text
    assert LATEST_NAME in text
    assert not _EMOJI.search(text)


def test_unconfigured_publish_skips_honestly(monkeypatch, capsys):
    import bll.config
    from tools import publish_release

    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {})
    assert publish_release.main() == 0
    out = capsys.readouterr().out
    assert "跳过发布" in out
    assert "release_dir" in out and "web_release" in out


def test_partial_web_config_does_not_upload(monkeypatch, capsys, tmp_path):
    """只填了一半的 web_release 不上传（也不猜缺的那半），但不拦本地一路。"""
    import bll.config
    from tools import publish_release

    fake_setup = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    fake_setup.parent.mkdir()
    fake_setup.write_bytes(b"not a real installer")
    local = tmp_path / "release"
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {
        "release_dir": str(local),
        "web_release": {"ssh_target": "root@example", "remote_dir": ""},
    })
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    assert publish_release.main() == 0
    out = capsys.readouterr().out
    assert "web_release）未配置，跳过" in out
    assert (local / "ERPF-Setup-latest.exe").is_file()
    assert (local / MANIFEST_NAME).read_text(encoding="utf-8").startswith("版本：9.9.9")
