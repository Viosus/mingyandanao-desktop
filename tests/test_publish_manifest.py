# -*- coding: utf-8 -*-
"""发布那一侧的签名更新清单（2026-10-11 应用内自动更新）。

零联网：ssh / scp 一律换成记录器或一碰就报错的桩；钥匙是每条用例自己现造的一把，公钥注进
`bll.update.manifest.PUBLIC_KEYS`（monkeypatch，用例一完就撤），发版机真正那把钥匙在数据盘上，
conftest 把 `data_root` 换成了临时目录，这里永远够不着它。

锁的几条：清单形状；签了用程序里的公钥验得过、改一个字就验不过；私钥与程序里的公钥对不上就拒发；
`--dry-run` 把 JSON 写到安装包旁边并说签没签上；**没有私钥真发返回 1、一个字节都不传**；
JSON **排在恒定名之后**上传；`--prune` 永远碰不到 `ERPF-latest*.json`；build_info 里的变体对不上就拒发；
`publish_resume` 同一套口径；`make_release_key` 只造一次、不印私钥。
"""

from __future__ import annotations

import hashlib
import inspect
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.update import manifest  # noqa: E402
from tools import publish_release as pr  # noqa: E402

_NOW = datetime(2026, 10, 12, 10, 0, 0)
_SHA = "ab" * 32
_WEB = {"ssh_target": "root@example", "remote_dir": "/srv/erpf", "public_url": "http://example/erpf/"}


def _throw(*_a, **_k):
    raise AssertionError("不该走到这里")


@pytest.fixture
def throwaway_key(monkeypatch, tmp_path):
    """一把只在这条用例里有效的钥匙：私钥落临时目录，公钥注进 PUBLIC_KEYS（key_id 用程序现在那个）。"""
    pem, pub = manifest.generate_private_key_pem()
    key_path = tmp_path / "keys" / "erpf_release_key.pem"
    key_path.parent.mkdir()
    key_path.write_bytes(pem)
    kid = pr.current_key_id()
    monkeypatch.setattr(manifest, "PUBLIC_KEYS", {kid: pub})
    return key_path, pem, pub, kid


@pytest.fixture
def no_ssh(monkeypatch):
    """ssh / scp 一碰就报错（真发那条路不许上传）。"""
    real_run = subprocess.run

    def guarded(cmd, *a, **k):
        if cmd and str(cmd[0]).lower() in ("ssh", "scp"):
            raise AssertionError(f"连了服务器：{list(cmd)[:2]}")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", guarded)


def _ready(monkeypatch, tmp_path, cfg: dict, variant: str = "win10") -> Path:
    """一份假安装包 + 闸门放行 + 不问服务器另一个变体（`main` 走到上传那一步之前的全部前置）。"""
    import bll.config

    v = pr.VARIANTS[variant]
    setup = tmp_path / "dist_installer" / v.setup_name("9.9.9")
    setup.parent.mkdir(exist_ok=True)
    setup.write_bytes(b"not a real installer " + variant.encode())
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {"web_release": dict(cfg)})
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    # 评测闸门（2026-11-08）不是这几条用例验的东西，真的 fail-closed 行为锁在 tests/test_eval_gate.py
    monkeypatch.setattr(pr, "_passes_eval_gate", lambda *_a, **_k: True)
    # 更新公告那一道（2026-12-07）也不是这几条用例验的东西，真的 fail-closed 行为锁在 tests/test_release_notes.py
    monkeypatch.setattr(pr, "_passes_notes_gate", lambda *_a, **_k: (True, ""))
    monkeypatch.setattr(pr, "_page_for_all_variants", _throw)
    monkeypatch.setattr(pr.sys, "argv", ["publish_release.py"])
    return setup


# ---------------------------------------------------------------- 名字与形状

def test_update_manifest_names_follow_the_variant_suffix():
    assert pr.VARIANTS["win10"].manifest_json == "ERPF-latest.json"
    assert pr.VARIANTS["win7"].manifest_json == "ERPF-latest-win7.json"
    assert pr.current_key_id() == manifest.CURRENT_KEY_ID      # 两边一个编号，不许各写一份


def test_update_manifest_payload_shape():
    v = pr.VARIANTS["win10"]
    p = pr.build_update_manifest("0.16.0", v, "ERPF-Setup-0.16.0.exe", 85012345, _SHA, _NOW)
    assert p == {"schema": 1, "variant": "win10", "version": "0.16.0", "file": "ERPF-Setup-0.16.0.exe",
                 "size": 85012345, "sha256": _SHA, "published_at": "2026-10-12 10:00:00", "notes": ""}
    assert p["schema"] == manifest.SCHEMA
    # 规范化字节两边 Python 版本一致的前提：只装 int / str
    assert all(isinstance(x, (int, str)) for x in p.values())
    # published_at 与文本清单同一个写法（同一个 now）
    assert p["published_at"] in pr.build_manifest("0.16.0", p["file"], _SHA, _NOW, v)
    w7 = pr.VARIANTS["win7"]
    q = pr.build_update_manifest("0.16.0", w7, w7.setup_name("0.16.0"), 1, _SHA, _NOW, notes="修了一处")
    assert q["variant"] == "win7" and q["file"] == "ERPF-Setup-0.16.0-win7.exe" and q["notes"] == "修了一处"


# ---------------------------------------------------------------- 签名与验签

def test_signed_manifest_verifies_with_the_embedded_keys(throwaway_key):
    _path, pem, _pub, kid = throwaway_key
    payload = pr.build_update_manifest("0.16.0", pr.VARIANTS["win10"], "ERPF-Setup-0.16.0.exe", 7, _SHA, _NOW)
    doc = manifest.sign(payload, pem, kid)
    assert set(doc) == {"payload", "sig", "key_id"} and doc["key_id"] == kid and doc["sig"]
    got, why = manifest.verify(doc)
    assert got == payload and why == ""

    doc2, why2 = pr.signed_update_doc(payload, pem)
    assert why2 == "" and doc2["key_id"] == kid
    text = pr.update_manifest_text(doc2)               # 落盘 / 上传的就是这份文本（缩进不影响签名）
    assert text.endswith("\n") and manifest.verify(json.loads(text))[0] == payload
    forged = json.loads(text)
    forged["payload"]["sha256"] = "cd" * 32            # 改一个字就验不过
    assert manifest.verify(forged)[0] is None


def test_signing_refuses_when_the_embedded_public_key_does_not_match(monkeypatch):
    pem, _pub = manifest.generate_private_key_pem()
    _other, other_pub = manifest.generate_private_key_pem()
    monkeypatch.setattr(manifest, "PUBLIC_KEYS", {pr.current_key_id(): other_pub})
    payload = pr.build_update_manifest("0.16.0", pr.VARIANTS["win10"], "x.exe", 1, _SHA, _NOW)
    doc, why = pr.signed_update_doc(payload, pem)
    assert doc is None and "对不上" in why


def test_signing_key_path_defaults_under_data_root_and_honours_the_config(tmp_path):
    from bll import config as cfg

    default = cfg.data_path("config", "erpf_release_key.pem")
    assert pr.signing_key_path({}) == default
    assert pr.signing_key_path({"signing_key": ""}) == default
    assert pr.signing_key_path({"signing_key": str(tmp_path / "k.pem")}) == tmp_path / "k.pem"
    pem, why = pr.load_signing_key({"signing_key": str(tmp_path / "k.pem")})
    assert pem is None and "make_release_key" in why and str(tmp_path / "k.pem") in why
    (tmp_path / "k.pem").write_bytes(b"-----BEGIN ENCRYPTED PRIVATE KEY-----\nx\n-----END ENCRYPTED PRIVATE KEY-----\n")
    pem, why = pr.load_signing_key({"signing_key": str(tmp_path / "k.pem")})
    assert pem is None and "口令" in why
    (tmp_path / "k.pem").write_bytes(b"not a key at all")
    pem, why = pr.load_signing_key({"signing_key": str(tmp_path / "k.pem")})
    assert pem is None and "不是 PEM 私钥" in why


# ---------------------------------------------------------------- --dry-run

def test_dry_run_writes_a_signed_manifest_next_to_the_installer(monkeypatch, tmp_path, capsys, throwaway_key, no_ssh):
    key_path, _pem, _pub, kid = throwaway_key
    setup = _ready(monkeypatch, tmp_path, dict(_WEB, signing_key=str(key_path)))
    assert pr.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "已签名" in out and kid in out and "没有连服务器" in out
    json_path = setup.parent / "ERPF-latest.json"
    assert json_path.is_file()
    got, why = manifest.verify(json.loads(json_path.read_text(encoding="utf-8")))
    assert why == ""
    assert got["version"] == "9.9.9" and got["file"] == setup.name and got["variant"] == "win10"
    assert got["sha256"] == hashlib.sha256(setup.read_bytes()).hexdigest()
    assert got["size"] == setup.stat().st_size and got["notes"] == ""
    assert not setup.with_suffix(".zip").exists(), "dry-run 不打 zip"

    # Win7 那份写 -win7 的名字；--notes 进 payload
    setup7 = _ready(monkeypatch, tmp_path, dict(_WEB, signing_key=str(key_path)), "win7")
    assert pr.main(["--win7", "--dry-run", "--notes", "修了一处"]) == 0
    got7, _ = manifest.verify(json.loads((setup7.parent / "ERPF-latest-win7.json").read_text(encoding="utf-8")))
    assert got7["variant"] == "win7" and got7["file"] == setup7.name and got7["notes"] == "修了一处"


def test_dry_run_without_a_key_says_the_publish_would_stop(monkeypatch, tmp_path, capsys, no_ssh):
    setup = _ready(monkeypatch, tmp_path, dict(_WEB))      # signing_key 留空 → 沙箱数据盘上没有那把钥匙
    assert pr.main(["--dry-run"]) == 0, "dry-run 的返回码由闸门说了算，缺钥匙只说不改码"
    out = capsys.readouterr().out
    assert "没签名" in out and "停下" in out and "make_release_key" in out
    doc = json.loads((setup.parent / "ERPF-latest.json").read_text(encoding="utf-8"))
    assert doc["sig"] == "" and doc["key_id"] == "" and doc["payload"]["version"] == "9.9.9"


# ---------------------------------------------------------------- 真发：fail-closed

def test_publish_stops_before_uploading_when_the_signing_key_is_missing(monkeypatch, tmp_path, capsys, no_ssh):
    setup = _ready(monkeypatch, tmp_path, dict(_WEB))
    monkeypatch.setattr(pr, "_publish_web", _throw)
    assert pr.main([]) == 1
    out = capsys.readouterr().out
    assert "签名私钥" in out and "什么都没上传" in out
    assert not setup.with_suffix(".zip").exists(), "停在上传之前：连 zip 都还没打"
    assert not (setup.parent / "ERPF-latest.json").exists()


def test_publish_stops_when_the_signed_manifest_would_not_verify(monkeypatch, tmp_path, capsys, no_ssh):
    pem, _pub = manifest.generate_private_key_pem()
    _other, other_pub = manifest.generate_private_key_pem()
    monkeypatch.setattr(manifest, "PUBLIC_KEYS", {pr.current_key_id(): other_pub})
    key_path = tmp_path / "k.pem"
    key_path.write_bytes(pem)
    _ready(monkeypatch, tmp_path, dict(_WEB, signing_key=str(key_path)))
    monkeypatch.setattr(pr, "_publish_web", _throw)
    assert pr.main([]) == 1
    out = capsys.readouterr().out
    assert "对不上" in out and "什么都没上传" in out


def test_allow_dirty_cannot_skip_the_signing_key(monkeypatch, tmp_path, capsys, no_ssh):
    """`--allow-dirty` 只放得过树脏那几条，私钥那一条它放不过。"""
    _ready(monkeypatch, tmp_path, dict(_WEB))
    monkeypatch.setattr(pr, "_publish_web", _throw)
    assert pr.main(["--allow-dirty"]) == 1
    assert "签名私钥" in capsys.readouterr().out


# ---------------------------------------------------------------- 上传顺序

def _run_publish_web(monkeypatch, tmp_path, variant: str, update_doc):
    v = pr.VARIANTS[variant]
    setup = tmp_path / "dist_installer" / v.setup_name("9.9.9")
    setup.parent.mkdir(exist_ok=True)
    setup.write_bytes(b"installer")
    zip_path = setup.with_suffix(".zip")
    zip_path.write_bytes(b"zip")
    calls: list = []

    def fake_run(cmd, *a, **k):
        calls.append(" ".join(str(x) for x in cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(pr.subprocess, "run", fake_run)
    rc = pr._publish_web(dict(_WEB), setup, "清单", "<html></html>", zip_path, v, prune=False, update_doc=update_doc)
    return rc, calls, setup


def test_update_manifest_is_uploaded_after_the_constant_names_are_in_place(monkeypatch, tmp_path):
    doc = {"payload": {"schema": 1, "version": "9.9.9"}, "sig": "c2ln", "key_id": "t"}
    rc, calls, setup = _run_publish_web(monkeypatch, tmp_path, "win10", doc)
    assert rc == 0
    # 原来那三步一个字不动、顺序不变：建目录 → 传包 → 落恒定名
    assert calls[0].startswith("ssh") and "mkdir -p /srv/erpf" in calls[0]
    assert calls[1].startswith("scp") and "ERPF-latest.json" not in calls[1], "清单不许混在包那一趟 scp 里"
    assert calls[2].startswith("ssh") and "cp -f ERPF-Setup-9.9.9.exe ERPF-Setup-latest.exe" in calls[2]
    cp_at = 2
    json_at = [i for i, c in enumerate(calls) if "ERPF-latest.json" in c]
    assert json_at and min(json_at) > cp_at, calls
    assert calls[json_at[0]].startswith("scp")
    assert any("chmod 644 ERPF-latest.json" in c for c in calls[json_at[0] + 1:]), "chmod 644 * 跑在它落地之前，要单独再给一次"
    # 传上去的就是这份清单，原样落在安装包旁边
    assert json.loads((setup.parent / "ERPF-latest.json").read_text(encoding="utf-8")) == doc


def test_win7_update_manifest_uses_its_own_name_and_the_old_steps_stay_three_without_it(monkeypatch, tmp_path):
    doc = {"payload": {"schema": 1}, "sig": "c2ln", "key_id": "t"}
    _rc, calls, setup = _run_publish_web(monkeypatch, tmp_path, "win7", doc)
    assert (setup.parent / "ERPF-latest-win7.json").is_file()
    assert any("ERPF-latest-win7.json" in c and c.startswith("scp") for c in calls)
    assert not any("ERPF-latest.json " in c for c in calls), "Win7 不许碰 Win10 的清单名"
    # 没有清单（老调用方）时还是原来那三步
    _rc, calls, _ = _run_publish_web(monkeypatch, tmp_path, "win10", None)
    assert len(calls) == 3 and not any("ERPF-latest" in c and ".json" in c for c in calls)


# ---------------------------------------------------------------- --prune 碰不到它

def test_prune_never_matches_the_update_manifests():
    names = ["ERPF-latest.json", "ERPF-latest-win7.json", "index.html"]
    for ver in ("0.1.0", "0.2.0", "0.3.0"):
        names += [f"ERPF-Setup-{ver}.exe", f"ERPF-Setup-{ver}-win7.exe"]
    for key in ("win10", "win7"):
        doomed = pr.files_to_prune(names, pr.VARIANTS[key], keep=1)
        assert doomed, "清理本身要在动（否则这条什么都没证明）"
        assert not [n for n in doomed if n.endswith(".json")], doomed
    assert pr.files_to_prune(["ERPF-latest.json", "ERPF-latest-win7.json"], pr.VARIANTS["win10"], keep=1) == []
    # 判据本身：正则要求 ERPF-Setup- 开头、版本数字起，清单名从结构上进不了名单
    assert 'r"^ERPF-Setup-(\\d' in inspect.getsource(pr.files_to_prune)


# ---------------------------------------------------------------- build_info 里的变体

def _stamp_passed(dist: Path, variant_key: str) -> None:
    from tools import verify_dist

    (dist / "ERPF.exe").write_bytes(b"fake exe " + variant_key.encode())
    checks = {k: "ok" for k in ("build_info", "templates", "secrets", "selftest", "dll_closure")}
    verify_dist.write_stamp(dist, verify_dist.make_stamp(dist, variant_key, [], checks))


def test_build_info_variant_mismatch_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr(pr, "_git", lambda *a: "aaaaaaa" if a[0] == "rev-parse" else "")
    v = pr.VARIANTS["win10"]
    internal = tmp_path / "dist" / v.dist_name / "_internal"
    internal.mkdir(parents=True)

    def build(variant):
        info = {"version": "9.9.9", "git_head": "aaaaaaa", "clean": True}
        if variant:
            info["variant"] = variant
        (internal / "build_info.json").write_text(json.dumps(info), encoding="utf-8")
        _stamp_passed(internal.parent, v.key)        # 戳认 build_info 的哈希，改一次就要重盖

    build("win7")
    ok, why = pr.check_build_is_publishable(v)
    assert not ok and any("变体" in r and "win7" in r for r in why), why
    build("win10")
    assert pr.check_build_is_publishable(v) == (True, [])
    build(None)                                       # 老包没这一格：照旧放行
    assert pr.check_build_is_publishable(v) == (True, [])


# ---------------------------------------------------------------- publish_resume 同一套口径

def _resume():
    sys.path.insert(0, str(ROOT / "tools"))
    import publish_resume

    return publish_resume


class _FakeRemote:
    def __init__(self, sha: str):
        self.dir = "/srv/erpf"
        self.calls: list = []
        self._sha = sha

    def run(self, cmd: str, *, stdin=None, timeout: int = 600):
        self.calls.append((cmd, stdin))
        return 0, "", ""

    def size(self, name):          # noqa: ARG002
        return 0

    def prefix_sha(self, name, n):  # noqa: ARG002
        return ""

    def sha(self, name):           # noqa: ARG002
        return self._sha


def test_resume_writes_the_signed_manifest_after_the_constant_names(monkeypatch, tmp_path, throwaway_key):
    rs = _resume()
    _path, pem, _pub, kid = throwaway_key
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    monkeypatch.setattr(rs, "VERSION", "9.9.9")
    setup = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    setup.parent.mkdir()
    setup.write_bytes(b"installer")
    monkeypatch.setattr(rs.pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    monkeypatch.setattr(rs, "resume_upload", lambda remote, path: None)
    remote = _FakeRemote(hashlib.sha256(setup.read_bytes()).hexdigest())

    rs.finish_variant(remote, pr.VARIANTS["win10"], _NOW, pem, notes="修了一处")
    cmds = [c for c, _ in remote.calls]
    cp_at = next(i for i, c in enumerate(cmds) if "cp -f ERPF-Setup-9.9.9.exe ERPF-Setup-latest.exe" in c)
    json_at = next(i for i, c in enumerate(cmds) if "ERPF-latest.json" in c)
    assert json_at > cp_at and json_at == len(cmds) - 1, cmds
    assert "chmod 644 '/srv/erpf/ERPF-latest.json'" in cmds[json_at]
    doc = json.loads(remote.calls[json_at][1].decode("utf-8"))
    got, why = manifest.verify(doc)
    assert why == "" and doc["key_id"] == kid
    assert got["version"] == "9.9.9" and got["file"] == setup.name and got["notes"] == "修了一处"
    assert got["sha256"] == remote.sha(setup.name) and got["size"] == setup.stat().st_size


def test_resume_stops_before_connecting_when_the_signing_key_is_missing(monkeypatch, tmp_path, capsys):
    rs = _resume()
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    monkeypatch.setattr(rs, "VERSION", "9.9.9")
    monkeypatch.setattr(rs, "load_paths_config", lambda: {"web_release": dict(_WEB)})
    monkeypatch.setattr(rs, "Remote", _throw)
    assert rs.main([]) == 1
    out = capsys.readouterr().out
    assert "签名私钥" in out and "没有连服务器" in out
    # 签不成（公钥对不上）也在续传之前停：finish_variant 一个字节都不传
    pem, _pub = manifest.generate_private_key_pem()
    _other, other_pub = manifest.generate_private_key_pem()
    monkeypatch.setattr(manifest, "PUBLIC_KEYS", {pr.current_key_id(): other_pub})
    (tmp_path / "dist_installer").mkdir()
    (tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe").write_bytes(b"installer")
    monkeypatch.setattr(rs.pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    monkeypatch.setattr(rs, "resume_upload", _throw)
    remote = _FakeRemote("x")
    with pytest.raises(SystemExit) as exc:
        rs.finish_variant(remote, pr.VARIANTS["win10"], _NOW, pem)
    assert "对不上" in str(exc.value) and remote.calls == []


def test_resume_dry_run_reports_the_key_without_connecting(monkeypatch, tmp_path, capsys, throwaway_key):
    rs = _resume()
    key_path, _pem, _pub, _kid = throwaway_key
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    monkeypatch.setattr(rs, "VERSION", "9.9.9")
    monkeypatch.setattr(rs, "Remote", _throw)
    monkeypatch.setattr(rs.pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    (tmp_path / "dist_installer").mkdir()
    (tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe").write_bytes(b"x")
    monkeypatch.setattr(rs, "load_paths_config", lambda: {"web_release": dict(_WEB, signing_key=str(key_path))})
    assert rs.main(["--dry-run"]) == 0
    assert "ERPF-latest.json" in capsys.readouterr().out
    monkeypatch.setattr(rs, "load_paths_config", lambda: {"web_release": dict(_WEB)})
    assert rs.main(["--dry-run"]) == 0
    assert "停下" in capsys.readouterr().out


# ---------------------------------------------------------------- make_release_key

def test_make_release_key_writes_the_pem_once_and_prints_only_the_public_key(tmp_path, capsys):
    sys.path.insert(0, str(ROOT / "tools"))
    import make_release_key as mk

    out = tmp_path / "keys" / "erpf_release_key.pem"
    assert mk.main(["--out", str(out)]) == 0
    pem = out.read_bytes()
    assert b"BEGIN PRIVATE KEY" in pem
    text = capsys.readouterr().out
    pub = manifest.public_key_b64(pem)
    assert pub in text and f'"{manifest.CURRENT_KEY_ID}": "{pub}",' in text
    assert "PRIVATE KEY" not in text, "私钥一个字都不许印"
    assert str(out) in text and "不进 git" in text
    # 第二次不许覆盖（正在用的钥匙被换掉而一句话不说，是最糟的那种）
    assert mk.main(["--out", str(out)]) == 1
    assert out.read_bytes() == pem and "--force" in capsys.readouterr().out
    assert mk.main(["--out", str(out), "--force"]) == 0
    assert out.read_bytes() != pem
    # 认不出的参数什么都不做
    assert mk.main(["--out", str(out), "--frce"]) == 2
    # 缺省位置 = 发版脚本会去读的那一处（两边各写一份路径的下场是「造在 A、去 B 找」）
    assert mk.default_key_path({}) == pr.signing_key_path({})
    assert mk.default_key_path({"signing_key": str(out)}) == out


def test_private_keys_are_gitignored():
    """`*.pem` 被 git 忽略——私钥只在发版机，误放进仓库也进不了 git。"""
    r = subprocess.run(["git", "check-ignore", "-q", "config/erpf_release_key.pem"],
                       cwd=str(ROOT), capture_output=True)
    assert r.returncode == 0, "config/*.pem 应当被 .gitignore 挡住"
    r = subprocess.run(["git", "check-ignore", "-q", "tools/anything.pem"], cwd=str(ROOT), capture_output=True)
    assert r.returncode == 0, "*.pem 应当被 .gitignore 挡住"
