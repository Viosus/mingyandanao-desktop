"""应用内自动更新的 bll 那一半（2026-10-11 用户「让客户不要每次都重新下我们的最新应用」）：版本比较、清单签名与验签、
取清单与下载（MockTransport）、断网闸门、状态、配置、重开脚本。零联网：conftest 会话级把 `client.block_network` 关上，
没注 transport 的请求一律拒；真 `Popen` 一次都不起（打桩）。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.update import client, config as upd_config, launcher, manifest, service, state, variant, versions  # noqa: E402

AUTH = {"enabled": True, "base_url": "http://106.15.230.133/"}       # 白名单里的那台主机（auth_provision._ALLOWED_HOSTS）


@pytest.fixture
def keypair(monkeypatch):
    pem, pub = manifest.generate_private_key_pem()
    monkeypatch.setitem(manifest.PUBLIC_KEYS, "test-key", pub)
    return pem, pub


def _payload(**over) -> dict:
    base = {"schema": 1, "variant": "win10", "version": "9.9.9", "file": "ERPF-Setup-9.9.9.exe", "size": 12,
            "sha256": hashlib.sha256(b"installer-12").hexdigest(), "published_at": "2026-10-12 10:00:00", "notes": "中文说明"}
    base.update(over)
    return base


def _transport(doc: dict, body: bytes = b"installer-12", *, status: int = 200, body_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith(".json"):
            return httpx.Response(status, json=doc)
        return httpx.Response(body_status, content=body, headers={"content-length": str(len(body))})
    return httpx.MockTransport(handler)


# ---------------------------------------------------------------- 版本比较

def test_version_compare_rules():
    assert versions.is_newer("0.16.0", "0.15.1")
    assert versions.is_newer("1.0", "0.16.0")
    assert versions.is_newer("0.15.10", "0.15.9")
    assert not versions.is_newer("0.15.1", "0.15.1")
    assert not versions.is_newer("0.15.0", "0.15.1")
    assert not versions.is_newer("", "0.15.1") and not versions.is_newer("abc", "0.15.1")
    assert versions.parse("1.2.x") == (1, 2, 0) and versions.parse("") == (0,)


# ---------------------------------------------------------------- 清单签名

def test_sign_and_verify_round_trip_and_tamper(keypair):
    pem, pub = keypair
    doc = manifest.sign(_payload(), pem, "test-key")
    assert manifest.canonical_bytes(_payload()) == manifest.canonical_bytes(json.loads(json.dumps(_payload())))
    payload, why = manifest.verify(doc)
    assert payload == _payload() and why == ""
    bad = dict(doc, payload=_payload(version="9.9.10"))
    assert manifest.verify(bad) == (None, "签名验不过。")
    bad = dict(doc, sig=doc["sig"][:-2] + "AA")
    assert manifest.verify(bad)[0] is None
    assert manifest.verify(dict(doc, key_id="nobody"))[0] is None
    assert manifest.verify(dict(doc, payload=_payload(schema=2)))[0] is None
    assert manifest.verify({"sig": "x"})[0] is None and manifest.verify("x")[0] is None
    assert manifest.public_key_b64(pem) == pub


def test_canonical_bytes_keep_chinese_and_sort_keys():
    a = manifest.canonical_bytes({"b": 1, "a": "中文"})
    assert a == '{"a":"中文","b":1}'.encode("utf-8")


# ---------------------------------------------------------------- 取清单、比版本（service.check）

def test_check_finds_a_newer_signed_version(keypair, monkeypatch):
    pem, _pub = keypair
    monkeypatch.setattr(service, "current_version", lambda: "0.15.1")
    doc = manifest.sign(_payload(), pem, "test-key")
    info, said = service.check("win10", transport=_transport(doc), auth_cfg=AUTH)
    assert info is not None and said == "有新版本 9.9.9。"
    assert info.file == "ERPF-Setup-9.9.9.exe" and info.url == "http://106.15.230.133/erpf/ERPF-Setup-9.9.9.exe"
    assert info.variant == "win10" and info.size == 12


def test_check_refuses_unsigned_other_variant_old_or_bad_manifests(keypair, monkeypatch):
    pem, _pub = keypair
    monkeypatch.setattr(service, "current_version", lambda: "0.15.1")
    unsigned = {"payload": _payload(), "sig": "", "key_id": ""}
    info, said = service.check("win10", transport=_transport(unsigned), auth_cfg=AUTH)
    assert info is None and said.startswith(service.SAID_BAD_SIG)
    other = manifest.sign(_payload(variant="win7"), pem, "test-key")
    assert service.check("win10", transport=_transport(other), auth_cfg=AUTH)[0] is None
    older = manifest.sign(_payload(version="0.15.1"), pem, "test-key")
    assert service.check("win10", transport=_transport(older), auth_cfg=AUTH) == (None, "已是最新版本 0.15.1。")
    weird = manifest.sign(_payload(file="../evil.exe"), pem, "test-key")
    assert service.check("win10", transport=_transport(weird), auth_cfg=AUTH)[0] is None
    assert service.check("win10", transport=_transport({}, status=404), auth_cfg=AUTH)[1] == client.SAID_NO_MANIFEST


def test_check_without_network_or_address_says_why_and_never_raises():
    def boom(request):
        raise httpx.ConnectError("no route", request=request)
    assert service.check("win10", transport=httpx.MockTransport(boom), auth_cfg=AUTH) == (None, client.SAID_NO_NET)
    assert service.check("win10", auth_cfg={"base_url": ""})[1] == client.SAID_NO_BASE_URL
    assert service.check("win10", auth_cfg={"base_url": "http://evil.example/"})[1] == client.SAID_HOST_NOT_ALLOWED
    # 没注 transport：会话级断网闸门拦下，一条请求都不发
    assert client.network_blocked()
    assert service.check("win10", auth_cfg=AUTH)[1] == client.network_blocked()


def test_manifest_url_is_derived_from_the_auth_host_only():
    url, why = client.manifest_url("win7", cfg=AUTH)
    assert url.startswith("http://106.15.230.133/erpf/ERPF-latest-win7.json?t=") and why == ""
    assert client.manifest_url("win10", cfg={"base_url": "http://user@106.15.230.133/"})[0] == ""
    assert client.file_url("http://h/erpf/ERPF-latest.json?t=5", "ERPF-Setup-1.exe") == "http://h/erpf/ERPF-Setup-1.exe"


# ---------------------------------------------------------------- 下载

def test_download_verifies_size_and_hash_and_cleans_up(keypair, tmp_path):
    info = service.UpdateInfo(version="9.9.9", file="ERPF-Setup-9.9.9.exe", size=12,
                              sha256=hashlib.sha256(b"installer-12").hexdigest(),
                              url="http://106.15.230.133/erpf/ERPF-Setup-9.9.9.exe", variant="win10")
    tmp_path = tmp_path / "upd"                               # conftest 的夹具会往 tmp_path 里放别的目录
    seen: list = []
    got, why = service.download_update(info, report=lambda d, t, n: seen.append((d, t, n)), transport=_transport({}),
                                       dir_=tmp_path)
    assert why == "" and got == tmp_path / info.file and got.read_bytes() == b"installer-12"
    assert seen and seen[-1] == (12, 12, info.file) and not list(tmp_path.glob("*.part"))
    # 已经下好的那份哈希对：不再下
    calls = []
    got2, _ = service.download_update(info, report=lambda d, t, n: calls.append(d), transport=httpx.MockTransport(
        lambda r: (_ for _ in ()).throw(AssertionError("不该再下"))), dir_=tmp_path)
    assert got2 == got and calls == [12]
    # 哈希不对：删掉半截、拒绝
    wrong = service.UpdateInfo(version="9.9.9", file="ERPF-Setup-9.9.9.exe", size=12, sha256="0" * 64,
                               url=info.url, variant="win10")
    got.unlink()
    assert service.download_update(wrong, transport=_transport({}), dir_=tmp_path) == (None, "下载下来的文件哈希对不上，没有用它。")
    assert not list(tmp_path.iterdir())
    # 大小不对
    short = service.UpdateInfo(version="9.9.9", file="ERPF-Setup-9.9.9.exe", size=99, sha256=info.sha256,
                               url=info.url, variant="win10")
    got, why = service.download_update(short, transport=_transport({}), dir_=tmp_path)
    assert got is None and "大小对不上" in why and not list(tmp_path.iterdir())
    # 中途停
    got, why = service.download_update(info, should_stop=lambda: True, transport=_transport({}), dir_=tmp_path)
    assert got is None and why == client.SAID_STOPPED and not list(tmp_path.iterdir())
    # 服务器 404
    got, why = service.download_update(info, transport=_transport({}, body_status=404), dir_=tmp_path)
    assert got is None and why == client.SAID_NO_MANIFEST


def test_download_refuses_without_space_or_transport(tmp_path, monkeypatch):
    info = service.UpdateInfo(version="9.9.9", file="ERPF-Setup-9.9.9.exe", size=12, sha256="0" * 64,
                              url="http://106.15.230.133/erpf/x.exe", variant="win10")
    assert service.download_update(info, dir_=tmp_path)[1] == client.network_blocked()
    import shutil

    class _Usage:
        free = 1

    monkeypatch.setattr(shutil, "disk_usage", lambda p: _Usage())
    assert service.download_update(info, transport=_transport({}), dir_=tmp_path) == (None, client.SAID_NO_SPACE)


# ---------------------------------------------------------------- 状态与配置

def test_state_round_trip_due_and_snooze():
    assert state.read() == state.UPDATE_STATE_DEFAULT        # conftest 把 ui.yaml 指到空沙箱
    assert state.due(_dt.datetime(2026, 10, 12, 9, 0), 24)
    assert state.mark_checked("2026-10-12 09:00:00", latest_seen="9.9.9")
    got = state.read()
    assert got["last_check"] == "2026-10-12 09:00:00" and got["latest_seen"] == "9.9.9"
    assert not state.due(_dt.datetime(2026, 10, 12, 20, 0), 24)
    assert state.due(_dt.datetime(2026, 10, 13, 9, 0), 24)
    assert state.snooze("9.9.9", "2026-10-13 08:00:00")
    at = _dt.datetime(2026, 10, 13, 9, 0)
    assert state.is_snoozed("9.9.9", now=at) and not state.is_snoozed("9.9.10", now=at)
    assert state.mark_checked("2026-10-13 09:00:00") and state.read()["latest_seen"] == "9.9.9"
    assert state.read({"update": {"last_check": ["bad"], "snoozed_version": 3}}) == {
        "last_check": "", "snoozed_version": "3", "snoozed_at": "", "latest_seen": ""}
    assert state.due(_dt.datetime(2026, 1, 1), 24, cfg={"update": {"last_check": "garbage"}})


def test_later_only_lasts_snooze_hours_and_old_records_do_not_count():
    """2026-11-26：「稍后」不再是永远跳过这一版——过了 `snooze_hours` 照问；只记了版本号、没记时间的老记录
    （11-26 之前点的「稍后」）不算数，那几台下一次启动照问。"""
    rec = {"update": {"snoozed_version": "1.22.0", "snoozed_at": "2026-11-26 09:00:00"}}
    assert state.is_snoozed("1.22.0", rec, now=_dt.datetime(2026, 11, 26, 20, 59), hours=12)
    assert not state.is_snoozed("1.22.0", rec, now=_dt.datetime(2026, 11, 26, 21, 0), hours=12)
    assert not state.is_snoozed("1.23.0", rec, now=_dt.datetime(2026, 11, 26, 10, 0), hours=12)
    assert not state.is_snoozed("1.22.0", {"update": {"snoozed_version": "1.22.0"}},
                                now=_dt.datetime(2026, 11, 26, 10, 0)), "没记时间的老「稍后」不算"
    assert not state.is_snoozed("1.22.0", rec, now=_dt.datetime(2026, 11, 25, 10, 0)), "时钟往回拨了也不算"
    assert state.SNOOZE_HOURS == upd_config.UPDATE_DEFAULTS["snooze_hours"]


def test_settings_merge_template_under_the_installed_copy_and_clamp():
    from bll.config import load_template_yaml

    assert load_template_yaml("app").get("update") == upd_config.UPDATE_DEFAULTS
    assert upd_config.settings({}) == upd_config.UPDATE_DEFAULTS           # 装机那份没有这一段：照模板 / 缺省
    got = upd_config.settings({"update": {"enabled": "false", "check_hours": 0, "timeout_s": "abc"}})
    assert got == {"enabled": False, "check_hours": 1, "snooze_hours": 12, "timeout_s": 20}
    assert upd_config.settings({"update": {"check_hours": 10000}})["check_hours"] == 720
    assert upd_config.settings({"update": {"snooze_hours": -3}})["snooze_hours"] == 1


def test_installed_copy_of_the_old_default_check_hours_does_not_count():
    """2026-11-26：缺省 24 → 6。10-11 之后装的机器那份 app.yaml 是整份抄的模板，24 是抄下来的老缺省——
    不认它，模板那个 6 在那些机器上才生效；人写的别的数照认。"""
    assert upd_config.UPDATE_DEFAULTS["check_hours"] == 6
    assert upd_config.settings({"update": {"check_hours": 24}})["check_hours"] == 6
    assert upd_config.settings({"update": {"check_hours": "24"}})["check_hours"] == 6
    assert upd_config.settings({"update": {"check_hours": 12}})["check_hours"] == 12


# ---------------------------------------------------------------- 变体与重开脚本

def test_variant_reads_build_info_and_source_run_cannot_install(tmp_path, monkeypatch):
    monkeypatch.setattr(variant, "app_dir", lambda: tmp_path)
    assert variant.current() in ("win10", "win7") and not variant.is_frozen()
    (tmp_path / "_internal").mkdir()
    (tmp_path / "_internal" / "build_info.json").write_text(json.dumps({"variant": "win7"}), encoding="utf-8")
    assert variant.current() == "win7"
    assert service.can_install() == (False, service.SAID_SOURCE_RUN)


def test_relauncher_script_is_ascii_and_spawn_strips_private_env(tmp_path, monkeypatch):
    cmd, cwd = launcher.plan(tmp_path / "ERPF-Setup-9.9.9.exe", dir_=tmp_path / "updates")
    bat = Path(cmd[3])
    assert cwd == tmp_path / "updates" and bat.is_file() and bat.read_bytes().isascii()
    text = bat.read_text(encoding="ascii")
    for flag in ("/SILENT", "/NORESTART", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTARTAPPLICATIONS", "tasklist", "ping -n 2"):
        assert flag in text, flag
    assert text.index("/wait") < text.index('start "" "%APP%"'), "先装完再重开程序"
    assert "&&" not in text, "两行各自跑：拒绝 UAC 也要重开程序"
    assert cmd[:3] == ["cmd.exe", "/d", "/c"] and cmd[4] == str(os.getpid()) and cmd[5].endswith("ERPF-Setup-9.9.9.exe")
    assert cmd[6] == str(launcher.app_exe()) and cmd[7].endswith("install.log")
    env = launcher.child_env({"_PYI_APPLICATION_HOME_DIR": "x", "_MEIPASS2": "y", "QT_QPA_PLATFORM": "offscreen", "PATH": "p"})
    assert env == {"PATH": "p"}
    spawned: dict = {}

    class _Proc:
        pass

    def fake_popen(args, **kw):
        spawned.update(args=args if isinstance(args, str) else list(args), kw=kw)
        return _Proc()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    launcher.spawn(cmd, cwd)
    want = launcher.command_line(cmd) if os.name == "nt" else cmd
    assert spawned["args"] == want and spawned["kw"]["cwd"] == str(cwd) and spawned["kw"]["close_fds"] is True
    # cmd /c 后面那一整串外面要再套一层引号（不然 cmd 剥掉头尾引号、脚本路径断成两截），参数各自带引号
    line = launcher.command_line(cmd)
    assert line.startswith('cmd.exe /d /c ""') and line.endswith('""') and f'"{cmd[4]}"' in line
    assert "QT_QPA_PLATFORM" not in spawned["kw"]["env"]
    if os.name == "nt":
        assert spawned["kw"]["creationflags"] & launcher.subprocess.CREATE_NO_WINDOW
