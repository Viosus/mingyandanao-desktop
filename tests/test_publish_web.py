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

from tools.publish_release import (LATEST_NAME, LATEST_RAW_NAME, LATEST_ZIP_NAME,
                                   MANIFEST_NAME, build_download_page, build_manifest,
                                   build_zip)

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


def test_download_page_offers_three_ways_out():
    """2026-09-06 两轮实测：http 站点上 Edge/Chrome 先拦 exe（请求都不发），
    换成 zip 之后 Edge 的 SmartScreen 又拦了一次（包没有代码签名证书）。
    所以页面必须同时给出：下载栏「保留」的完整两步、zip、以及扩展名不被拦的 .dat。"""
    page = build_download_page("0.5.0", "ERPF-Setup-0.5.0.exe", 74052617, _SHA, _NOW,
                               zip_name="ERPF-Setup-0.5.0.zip")
    assert LATEST_ZIP_NAME in page and LATEST_RAW_NAME in page
    assert "保留" in page and "仍然保留" in page      # 两级确认都要写，很多人卡在第二级
    assert "代码签名证书" in page                     # 如实说清为什么被拦，不含糊
    assert ".exe" in page and "文件扩展名" in page    # 改名的办法要给全
    assert "微信" in page and "仍要运行" in page
    assert not _EMOJI.search(page)
    # 没打出 zip 时（打包失败的降级路径）不留死链，但 .dat 那条恒在（它不依赖打包）
    plain = build_download_page("0.5.0", "ERPF-Setup-0.5.0.exe", 74052617, _SHA, _NOW)
    assert LATEST_ZIP_NAME not in plain and LATEST_RAW_NAME in plain


def test_zip_carries_the_installer_uncompressed(tmp_path):
    """zip 里就是那一个 exe 加一份清单；ZIP_STORED 不再压（exe 已经压过）。"""
    setup = tmp_path / "ERPF-Setup-0.5.0.exe"
    setup.write_bytes(b"installer bytes" * 100)
    out = build_zip(setup, build_manifest("0.5.0", setup.name, _SHA, _NOW))
    assert out.name == "ERPF-Setup-0.5.0.zip"
    import zipfile

    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == sorted([setup.name, MANIFEST_NAME])
        assert z.read(setup.name) == setup.read_bytes()
        assert _SHA in z.read(MANIFEST_NAME).decode("utf-8")
        assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())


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
    # 这条用例验的是**发布分路**，与「包干不干净」那道闸门无关；tmp_path 不是 git 仓库、
    # 也没有 build_info.json，闸门会如实拒发（fail-closed 就该这样），所以这里显式放行它。
    # 闸门本身的行为另有用例锁：tests/test_packaging.py 的三条 + 本文件末尾那条。
    monkeypatch.setattr(publish_release, "check_build_is_publishable", lambda: (True, []))
    assert publish_release.main() == 0
    out = capsys.readouterr().out
    assert "web_release）未配置，跳过" in out
    assert (local / "ERPF-Setup-latest.exe").is_file()
    # 本地取包目录也放两条备选，且都是同一份包
    assert (local / LATEST_ZIP_NAME).is_file()
    assert (local / LATEST_RAW_NAME).read_bytes() == fake_setup.read_bytes()
    assert (local / MANIFEST_NAME).read_text(encoding="utf-8").startswith("版本：9.9.9")


def test_dirty_build_is_not_published_anywhere(monkeypatch, capsys, tmp_path):
    """闸门拒发时**一个文件都不落地**——本地取包目录也算发布渠道（2026-09-08）。

    背景：打包读的是工作树不是 commit，谁没提交的改动只要构建那一刻在磁盘上就进了包。
    实施人员就是从取包目录拿包去装机的，所以它和云端一路同等对待。
    """
    import bll.config
    from tools import publish_release

    fake_setup = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    fake_setup.parent.mkdir()
    fake_setup.write_bytes(b"not a real installer")
    local = tmp_path / "release"
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {"release_dir": str(local)})
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(publish_release, "check_build_is_publishable",
                        lambda: (False, ["构建那一刻工作树不干净：包里可能夹带了没提交的改动。"]))
    monkeypatch.setattr(publish_release.sys, "argv", ["publish_release.py"])

    assert publish_release.main() == 1
    out = capsys.readouterr().out
    assert "不能发给客户" in out and "什么都没上传" in out
    assert not local.exists(), "拒发时不该往取包目录里放任何东西"


def test_allow_dirty_publishes_but_leaves_a_trace(monkeypatch, capsys, tmp_path):
    """逃生口放行，但这次强发必须留痕（否则「用过逃生口」这件事本身无迹可查）。"""
    import bll.config
    from tools import publish_release

    fake_setup = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    fake_setup.parent.mkdir()
    fake_setup.write_bytes(b"not a real installer")
    local = tmp_path / "release"
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {"release_dir": str(local)})
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(publish_release, "check_build_is_publishable",
                        lambda: (False, ["构建那一刻工作树不干净。"]))
    monkeypatch.setattr(publish_release.sys, "argv", ["publish_release.py", "--allow-dirty"])

    assert publish_release.main() == 0
    assert (local / "ERPF-Setup-latest.exe").is_file()
    log = (tmp_path / "dist_installer" / "publish.log").read_text(encoding="utf-8")
    assert "--allow-dirty" in log and "不干净" in log
