"""ERP 助手扩展由电脑版代为更新（`bll/update/erp_extension.py` + `tools/publish_erp_extension.py`，2026-10-27）。

用户：「现在拓展能不能自动升级？不能就加一个功能」→ 选「电脑版代为更新」。钉住的：

- 发版工具打出来的包：最上层一份 manifest.json、其余全在 `v<版本>/` 下、manifest 里的路径接上 `v<版本>/`，
  备份与说明不进包，同一份源码打两遍字节相同；**客户端那一套 `validate_zip` 收它**（两边一份口径）；
- `check()`：本厂资料没写 ERP 地址一个请求都不发；签名验不过、不是扩展的清单（电脑版的）、不是本厂 ERP 的、
  文件名与版本对不上一律不装；同一版不重装；
- `install()`：解进 `v<版本>/`、manifest 最后换上；升级时老版本目录留着（ERP 页面开着的那台还在读它）、只留最新几个；
  数据根目录不在不建；
- `validate_zip`：`..`、包外路径、反斜杠、认不得的后缀、链接、manifest 版本对不上、引用的文件包里没有，都不收；
- 侧栏「ERP」起 Edge 时带上装好的扩展；关于页那一格。

零联网：MockTransport；签名用现造的测试钥匙（`manifest.PUBLIC_KEYS` 临时多一把）。
"""

from __future__ import annotations

import io
import json
import stat
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import erp_web  # noqa: E402
from bll.update import erp_extension as ext  # noqa: E402
from bll.update import manifest  # noqa: E402
from tools import publish_erp_extension as pub  # noqa: E402

AUTH = {"enabled": True, "base_url": "http://106.15.230.133/"}      # 白名单里的那台主机
PROF = {"erp": {"url": "https://bjjxqc.lkderp.com/"}}
ERP_HOST = "bjjxqc.lkderp.com"


def _src(tmp_path: Path, version: str = "1.3.0") -> Path:
    """一份像真扩展的源码文件夹（扁平，manifest 在最上层）。"""
    src = tmp_path / f"src-{version}"
    (src / "adapters").mkdir(parents=True)
    doc = {
        "manifest_version": 3, "name": "测试 Kernel", "version": version,
        "permissions": ["storage", "scripting", "alarms"],
        "host_permissions": [f"https://{ERP_HOST}/*", "https://106.15.230.133/*"],
        "content_scripts": [
            {"matches": [f"https://{ERP_HOST}/*"], "js": ["protocol.js", "content.js"], "run_at": "document_idle"},
            {"matches": ["https://106.15.230.133/app/*"], "js": ["server-bridge.js"]},
        ],
        "background": {"service_worker": "background.js"},
    }
    (src / "manifest.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in ("protocol.js", "content.js", "server-bridge.js", "background.js"):
        (src / name).write_text(f"// {name} {version}\n", encoding="utf-8")
    (src / "adapters" / "lkderp.js").write_text(f"// adapter {version}\n", encoding="utf-8")
    (src / "README.md").write_text("说明\n", encoding="utf-8")
    (src / "manifest.json.pre-20261024.bak").write_text("{}", encoding="utf-8")
    return src


@pytest.fixture
def key(monkeypatch):
    pem, pub_b64 = manifest.generate_private_key_pem()
    monkeypatch.setitem(manifest.PUBLIC_KEYS, "test-key", pub_b64)
    return pem


def _release(src: Path, pem, *, hosts=None, version_override=None, product=ext.PRODUCT) -> tuple:
    """(签过名的清单, zip 字节, 文件名)。"""
    data, version, doc, why = pub.build_zip(src)
    assert data is not None, why
    file_name = f"ERP-extension-{version}.zip"
    payload = pub.build_payload(version_override or version, file_name, data,
                                hosts if hosts is not None else pub.erp_hosts(doc), datetime(2026, 10, 27, 10, 0, 0))
    if product is None:
        payload.pop("product")
    else:
        payload["product"] = product
    return manifest.sign(payload, pem, "test-key"), data, file_name


def _server(doc, data: bytes, file_name: str, calls: list | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path)
        if request.url.path == f"/erpf/{ext.MANIFEST_NAME}":
            return httpx.Response(200, json=doc)
        if request.url.path == f"/erpf/{file_name}":
            return httpx.Response(200, content=data, headers={"content-length": str(len(data))})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def _check_and_install(transport, where=None):
    info, said = ext.check(transport=transport, auth_cfg=AUTH, prof=PROF, where=where)
    assert info is not None, said
    return ext.install(info, transport=transport, where=where)


# ------------------------------------------------------------ 打包

def test_the_release_tool_builds_a_versioned_package_the_client_accepts(tmp_path) -> None:
    src = _src(tmp_path)
    data, version, doc, why = pub.build_zip(src)
    assert (version, why) == ("1.3.0", "")
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert names[0] == "manifest.json"
    assert all(n == "manifest.json" or n.startswith("v1.3.0/") for n in names)
    assert "v1.3.0/adapters/lkderp.js" in names
    assert not any("README" in n or n.endswith(".bak") for n in names), "备份与说明不进包"
    packed = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("manifest.json"))
    assert packed["background"]["service_worker"] == "v1.3.0/background.js"
    assert packed["content_scripts"][0]["js"] == ["v1.3.0/protocol.js", "v1.3.0/content.js"]
    assert packed["content_scripts"][0]["matches"] == [f"https://{ERP_HOST}/*"], "matches 不动"
    assert pub.build_zip(src)[0] == data, "同一份源码打两遍字节相同"
    path = tmp_path / "x.zip"
    path.write_bytes(data)
    got, why = ext.validate_zip(path, "1.3.0")
    assert why == "" and json.loads(got)["version"] == "1.3.0"
    assert pub.erp_hosts(doc) == ["106.15.230.133", ERP_HOST]


def test_the_release_tool_refuses_a_file_the_client_would_not_take(tmp_path) -> None:
    src = _src(tmp_path)
    (src / "helper.exe").write_bytes(b"MZ")
    data, _version, _doc, why = pub.build_zip(src)
    assert data is None and "helper.exe" in why


def test_the_release_tool_dry_run_signs_and_uploads_nothing(tmp_path, monkeypatch, key, capsys) -> None:
    import tools.publish_release as pr

    src = _src(tmp_path)
    keyfile = tmp_path / "k.pem"
    keyfile.write_bytes(key)
    monkeypatch.setattr("bll.config.load_paths_config",
                        lambda: {"web_release": {"ssh_target": "root@x", "remote_dir": "/opt/erpf/dist",
                                                 "signing_key": str(keyfile)}})
    monkeypatch.setattr(pr, "current_key_id", lambda: "test-key")
    ran = []
    monkeypatch.setattr(pub.subprocess, "run", lambda *a, **k: ran.append(a))
    out = tmp_path / "out"
    assert pub.main(["--src", str(src), "--out", str(out), "--dry-run"]) == 0
    assert ran == [], "--dry-run 不上传"
    doc = json.loads((out / ext.MANIFEST_NAME).read_text(encoding="utf-8"))
    payload, why = manifest.verify(doc)
    assert why == "" and payload["product"] == ext.PRODUCT and payload["file"] == "ERP-extension-1.3.0.zip"
    assert (out / "ERP-extension-1.3.0.zip").is_file()
    assert pub.main(["--src", str(src), "--bogus"]) == 2


# ------------------------------------------------------------ 查与装

def test_no_erp_address_means_no_request_at_all() -> None:
    def boom(request):
        raise AssertionError("本厂没用 ERP 不许去下载服务器")
    assert ext.check(transport=httpx.MockTransport(boom), auth_cfg=AUTH, prof={}) == (None, ext.SAID_NO_ERP)
    assert ext.status({}) == "", "关于页那一行不摆"


def test_check_and_install_end_to_end(tmp_path, key) -> None:
    doc, data, name = _release(_src(tmp_path), key)
    calls: list = []
    version, said = _check_and_install(_server(doc, data, name, calls))
    assert (version, said) == ("1.3.0", ext.said_updated("1.3.0"))
    where = ext.folder()
    assert ext.installed_version() == "1.3.0"
    assert json.loads((where / "manifest.json").read_text(encoding="utf-8"))["background"]["service_worker"] \
        == "v1.3.0/background.js"
    assert (where / "v1.3.0" / "adapters" / "lkderp.js").read_text(encoding="utf-8") == "// adapter 1.3.0\n"
    assert not list(where.glob("*.part")), "没装完的不留"
    assert not (ext._cache_dir() / name).exists(), "装完删掉下载的包"     # noqa: SLF001
    assert ext.status(PROF) == f"1.3.0（{where}）"
    # 同一版不重装
    assert ext.check(transport=_server(doc, data, name), auth_cfg=AUTH, prof=PROF) == (None, ext.said_latest("1.3.0"))


def test_an_upgrade_keeps_the_running_versions_folder_and_prunes_old_ones(tmp_path, key) -> None:
    for i, ver in enumerate(("1.3.0", "1.3.1", "1.3.2", "1.3.3", "1.3.4")):
        doc, data, name = _release(_src(tmp_path / str(i), ver), key)
        assert _check_and_install(_server(doc, data, name))[0] == ver
        assert ext.installed_version() == ver
    dirs = sorted(p.name for p in ext.folder().iterdir() if p.is_dir())
    assert dirs == ["v1.3.1", "v1.3.2", "v1.3.3", "v1.3.4"], "只留最新四个（含现在这一版）"
    (ext.folder() / "我自己放的.txt").write_text("x", encoding="utf-8")
    ext.prune(ext.folder(), "1.3.4", keep=1)
    assert sorted(p.name for p in ext.folder().iterdir()) == ["manifest.json", "v1.3.4", "我自己放的.txt"], \
        "认不出的名字一律不动"


@pytest.mark.parametrize("case", ["no_product", "other_host", "bad_sig", "name_mismatch", "no_hosts"])
def test_check_refuses_what_is_not_ours(tmp_path, key, case) -> None:
    src = _src(tmp_path)
    if case == "no_product":
        doc, data, name = _release(src, key, product=None)
    elif case == "other_host":
        doc, data, name = _release(src, key, hosts=["other.lkderp.com"])
    elif case == "no_hosts":
        doc, data, name = _release(src, key, hosts=[])
    elif case == "name_mismatch":
        doc, data, name = _release(src, key, version_override="1.3.9")
    else:
        doc, data, name = _release(src, key)
        doc["payload"]["size"] += 1                                   # 改了正文，签名就对不上
    info, said = ext.check(transport=_server(doc, data, name), auth_cfg=AUTH, prof=PROF)
    assert info is None
    expect = {"no_product": ext.SAID_NOT_EXTENSION, "other_host": "不是给本厂 ERP", "bad_sig": ext.SAID_BAD_SIG,
              "name_mismatch": ext.SAID_BAD_FIELDS, "no_hosts": ext.SAID_BAD_FIELDS}[case]
    assert expect in said
    assert ext.installed_version() == ""


def test_the_desktop_manifest_is_not_taken_as_an_extension(tmp_path, key) -> None:
    """电脑版自己的清单（有 variant、没有 product）放到扩展那个名字上也不装。"""
    payload = {"schema": 1, "variant": "win10", "version": "9.9.9", "file": "ERPF-Setup-9.9.9.exe", "size": 10,
               "sha256": "0" * 64, "published_at": "", "notes": ""}
    doc = manifest.sign(payload, key, "test-key")
    assert ext.check(transport=_server(doc, b"", "x"), auth_cfg=AUTH, prof=PROF) == (None, ext.SAID_NOT_EXTENSION)


def test_install_does_not_create_a_missing_data_root(tmp_path, key, monkeypatch) -> None:
    doc, data, name = _release(_src(tmp_path), key)
    info, _ = ext.check(transport=_server(doc, data, name), auth_cfg=AUTH, prof=PROF)
    gone = tmp_path / "不存在的盘"
    monkeypatch.setattr("bll.config._data_root", lambda: gone)
    version, said = ext.install(info, transport=_server(doc, data, name))
    assert version is None and "不存在" in said
    assert not gone.exists()


def test_a_bad_download_is_not_used(tmp_path, key) -> None:
    doc, data, name = _release(_src(tmp_path), key)
    info, _ = ext.check(transport=_server(doc, data, name), auth_cfg=AUTH, prof=PROF)
    version, said = ext.install(info, transport=_server(doc, data[:-5] + b"xxxxx", name))
    assert version is None and "哈希对不上" in said
    assert ext.installed_version() == ""


# ------------------------------------------------------------ 包里装着什么

def _zip(tmp_path: Path, entries: dict, *, link: str = "") -> Path:
    path = tmp_path / "bad.zip"
    with zipfile.ZipFile(str(path), "w") as zf:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            if name == link:
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, data)
    return path


def _good_manifest(version: str = "1.3.0", js: str = "v1.3.0/a.js") -> bytes:
    return json.dumps({"manifest_version": 3, "version": version, "background": {"service_worker": js}}).encode()


@pytest.mark.parametrize("entries,link,expect", [
    ({"manifest.json": _good_manifest(), "v1.3.0/a.js": b"", "v1.3.0/../x.js": b""}, "", "不合规"),
    ({"manifest.json": _good_manifest(), "v1.3.0/a.js": b"", "x.js": b""}, "", "不在 v1.3.0/ 下"),
    ({"manifest.json": _good_manifest(), "v1.3.0/a.js": b"", "v1.3.0/run.exe": b""}, "", "不该有"),
    ({"manifest.json": _good_manifest(), "v1.3.0/a.js": b""}, "v1.3.0/a.js", "链接"),
    ({"manifest.json": _good_manifest("1.3.1"), "v1.3.0/a.js": b""}, "", "不是 1.3.0"),
    ({"manifest.json": _good_manifest(js="v1.3.0/missing.js"), "v1.3.0/a.js": b""}, "", "包里没有"),
    ({"manifest.json": _good_manifest(js="a.js"), "v1.3.0/a.js": b""}, "", "包里没有"),
    ({"v1.3.0/a.js": b""}, "", "没有 manifest.json"),
    ({"manifest.json": b"not json", "v1.3.0/a.js": b""}, "", "不是约定的格式"),
])
def test_validate_zip_refuses(tmp_path, entries, link, expect) -> None:
    got, why = ext.validate_zip(_zip(tmp_path, entries, link=link), "1.3.0")
    assert got is None and expect in why


def test_validate_zip_takes_a_minimal_good_package(tmp_path) -> None:
    got, why = ext.validate_zip(_zip(tmp_path, {"manifest.json": _good_manifest(), "v1.3.0/a.js": b"//"}), "1.3.0")
    assert why == "" and got


# ------------------------------------------------------------ ERP 键与关于页

def test_the_erp_window_loads_the_installed_extension(tmp_path, key, monkeypatch) -> None:
    profile = Path("D:/数据/erp_web/甲")
    assert erp_web.edge_command("msedge.exe", "https://x/", profile)[-1] == "--no-default-browser-check"
    cmd = erp_web.edge_command("msedge.exe", "https://x/", profile, Path("D:/数据/erp_extension"))
    assert cmd[-1] == f"--load-extension={Path('D:/数据/erp_extension')}"
    assert erp_web.managed_extension() is None, "没装就不带"
    doc, data, name = _release(_src(tmp_path), key)
    _check_and_install(_server(doc, data, name))
    assert erp_web.managed_extension() == ext.folder()

    started: list = []
    monkeypatch.setattr(erp_web, "LAUNCH_ENABLED", True)
    monkeypatch.setattr(erp_web, "find_edge", lambda: "msedge.exe")
    monkeypatch.setattr(erp_web, "account_name", lambda: "甲")
    monkeypatch.setattr(erp_web, "_popen", lambda c: started.append(list(c)))
    assert erp_web.open_erp(PROF) == (True, "已打开 ERP。")
    assert started[0][-1] == f"--load-extension={ext.folder()}"


def test_about_says_not_installed_when_the_factory_uses_erp() -> None:
    assert ext.status(PROF) == "未安装"
