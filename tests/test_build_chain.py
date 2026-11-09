"""发版链的护栏（2026-10-04 卡顿与瘦身第二波 W19）：构建与发布分开、发布认检查戳、
批处理行尾钉成 CRLF、发布脚本认参数、git 不抢别人的锁。

零联网：发布脚本的 `--help` / `--dry-run` / 认不出的参数这几条，都把 ssh / scp / socket 换成
一碰就报错的桩，证明它们一个连接都不开。
"""

from __future__ import annotations

import ast
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import publish_release as pr  # noqa: E402
from tools import verify_dist as vd  # noqa: E402


def _git(*args: str) -> str:
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=false", *args],
                          cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                          check=True, timeout=30).stdout


# ---------------------------------------------------------------- 批处理行尾

def _tracked_batch_files() -> list:
    names = [n for n in _git("ls-files", "-z", "--", "*.bat", "*.cmd").split("\0") if n]
    assert "build_installer.bat" in names and "build_windows.bat" in names
    return names


def test_every_tracked_batch_file_is_crlf_on_disk() -> None:
    """cmd.exe 只认 CRLF：裸 LF 的 .bat 在 chcp 65001 下被从中间切断（2026-08-27 实测）。

    .gitattributes 管检出，管不到「工具事后把文件写成 LF」，所以逐个看磁盘上的字节。
    build_installer.bat 里那段「build_windows.bat 是 LF 就自己再打一次」的兜底就是靠这条才删的。"""
    bad = []
    for name in _tracked_batch_files():
        data = (ROOT / name).read_bytes()
        lone_lf = data.count(b"\n") - data.count(b"\r\n")
        if lone_lf or data.count(b"\r") != data.count(b"\r\n"):
            bad.append(f"{name}（{lone_lf} 处裸 LF）")
    assert not bad, "这些批处理不是 CRLF：" + "、".join(bad)


def test_gitattributes_pins_batch_files_to_crlf() -> None:
    """检出时一律 CRLF，不看各台机器的 core.autocrlf。"""
    for name in _tracked_batch_files():
        out = _git("check-attr", "eol", "--", name)
        assert out.strip().endswith("eol: crlf"), f"{name}：{out.strip()}"


# ---------------------------------------------------------------- 构建只构建

def _bat_code(name: str) -> list:
    return [line.strip() for line in (ROOT / name).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().lower().startswith(("rem", "echo", "::"))]


def test_build_installer_builds_but_never_publishes() -> None:
    """试打一个包不许等于发到下载页（发版机上 web_release 是配好的）。发布只走 publish_release.py。"""
    code = _bat_code("build_installer.bat")
    assert not [line for line in code if "publish_release" in line], \
        "build_installer.bat 里不许有调发布脚本的命令（echo 一句用法可以）"
    assert not [line for line in code if line.startswith(":fallback")], "LF 兜底那段已经删了"


def test_build_installer_verifies_the_package_before_iscc() -> None:
    code = _bat_code("build_installer.bat")
    verify = next(i for i, line in enumerate(code) if "tools\\verify_dist.py" in line)
    iscc = next(i for i, line in enumerate(code) if line.startswith('"%ISCC%"'))
    assert verify < iscc
    assert code[verify + 1].startswith("if errorlevel 1"), "检查没过要停下，不许往下编安装包"


def test_build_installer_finds_per_user_inno_setup() -> None:
    """装成「仅当前用户」时 ISCC 在 %LOCALAPPDATA%\\Programs 下；原先只扫 Program Files。"""
    code = _bat_code("build_installer.bat")
    assert any(line.startswith('for /d %%D in ("%LOCALAPPDATA%\\Programs\\Inno Setup*")') for line in code)


# ---------------------------------------------------------------- 检查戳与发布闸门

def _fake_built(tmp_path: Path, variant: str = "win10", head: str = "abc1234") -> Path:
    dist = tmp_path / "dist" / vd.VARIANT_DIST[variant]
    (dist / "_internal").mkdir(parents=True)
    (dist / "_internal" / "build_info.json").write_text(
        json.dumps({"version": "9.9.9", "built_at": "2026-10-04T12:00:00", "git_head": head, "clean": True}),
        encoding="utf-8")
    (dist / "ERPF.exe").write_bytes(b"fake exe")
    return dist


def _all_ok() -> dict:
    return {k: "ok" for k in ("build_info", "templates", "secrets", "selftest", "dll_closure")}


@pytest.fixture
def gate(tmp_path, monkeypatch):
    """放行审的前三条都过（build_info clean、HEAD 一致、树干净），只看第四条（检查戳）。"""
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr(pr, "_git", lambda *a: "abc1234" if a[0] == "rev-parse" else "")
    return tmp_path


def test_publish_refuses_a_dist_without_a_stamp(gate) -> None:
    _fake_built(gate)
    ok, reasons = pr.check_build_is_publishable(pr.VARIANTS["win10"])
    assert not ok and any("verify_dist" in r for r in reasons), reasons


def test_publish_accepts_a_matching_passed_stamp(gate) -> None:
    dist = _fake_built(gate)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", [], _all_ok()))
    assert pr.check_build_is_publishable(pr.VARIANTS["win10"]) == (True, [])


def test_publish_refuses_a_failed_or_incomplete_stamp(gate) -> None:
    dist = _fake_built(gate)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", ["selftest"], dict(_all_ok(), selftest="fail")))
    ok, reasons = pr.check_build_is_publishable(pr.VARIANTS["win10"])
    assert not ok and any("selftest" in r for r in reasons), reasons
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", [], dict(_all_ok(), selftest="skipped")))
    ok, reasons = pr.check_build_is_publishable(pr.VARIANTS["win10"])
    assert not ok and any("incomplete" in r for r in reasons), reasons


def test_publish_refuses_a_stamp_for_another_build(gate) -> None:
    """戳是上一次构建留下的（重新打过包、换过 exe）就不认——查过的不是眼前这个包。"""
    dist = _fake_built(gate)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", [], _all_ok()))
    (dist / "ERPF.exe").write_bytes(b"rebuilt exe")
    ok, reasons = pr.check_build_is_publishable(pr.VARIANTS["win10"])
    assert not ok and any("ERPF.exe" in r for r in reasons), reasons

    (dist / "ERPF.exe").write_bytes(b"fake exe")
    info = dist / "_internal" / "build_info.json"
    info.write_text(info.read_text(encoding="utf-8").replace("12:00:00", "12:30:00"), encoding="utf-8")
    ok, reasons = pr.check_build_is_publishable(pr.VARIANTS["win10"])
    assert not ok and any("重新构建" in r for r in reasons), reasons


def test_each_variant_is_judged_by_its_own_stamp(gate) -> None:
    w10 = _fake_built(gate, "win10")
    _fake_built(gate, "win7")
    vd.write_stamp(w10, vd.make_stamp(w10, "win10", [], _all_ok()))
    assert pr.check_build_is_publishable(pr.VARIANTS["win10"])[0]
    assert not pr.check_build_is_publishable(pr.VARIANTS["win7"])[0]


def test_variant_dirs_agree_between_verify_and_publish() -> None:
    assert {k: v.dist_name for k, v in pr.VARIANTS.items()} == vd.VARIANT_DIST


# ---------------------------------------------------------------- verify_dist 自己的判据

def test_stamp_carries_no_paths_or_user_names(tmp_path) -> None:
    """这份戳随安装包发到客户机器上：只写事实。"""
    dist = _fake_built(tmp_path)
    stamp = vd.make_stamp(dist, "win10", [], _all_ok())
    # manifest_sha256 是文件清单（相对路径 + 大小）的哈希，戳里只有哈希、没有路径（2026-10-04 复核）
    assert set(stamp) == {"variant", "git_head", "build_info_sha256", "exe_sha256", "manifest_sha256",
                          "result", "failed", "checks", "verified_at"}
    text = json.dumps(stamp, ensure_ascii=False)
    assert str(tmp_path) not in text and os.environ.get("USERNAME", "\0") not in text


def test_win7_dll_rules_do_not_trust_the_build_host() -> None:
    """Win7 那一半不拿这台 Win11 的 System32 当判据：UCRT 要打在包里，Win8 以后才有的都算缺。"""
    sysdir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    ok = lambda name, variant, have=frozenset(): vd._resolvable(name, variant, set(have), sysdir)  # noqa: E731
    assert not ok("api-ms-win-crt-heap-l1-1-0.dll", "win7")
    assert ok("api-ms-win-crt-heap-l1-1-0.dll", "win7", {"api-ms-win-crt-heap-l1-1-0.dll"})
    assert not ok("ucrtbase.dll", "win7")
    assert not ok("api-ms-win-core-path-l1-1-0.dll", "win7"), "python314.dll 在 Win7 上起不来就是缺它"
    assert ok("api-ms-win-core-synch-l1-1-0.dll", "win7")
    assert ok("kernel32.dll", "win7") and ok("dwmapi.dll", "win7")
    for newer in ("d3d12.dll", "shcore.dll", "icuuc.dll", "combase.dll"):
        assert not ok(newer, "win7"), newer
    assert ok("api-ms-win-core-path-l1-1-0.dll", "win10")
    assert not ok("surely-not-a-real-dll.dll", "win10")


def test_win7_flags_win8_only_functions_even_when_the_dll_is_there(tmp_path, monkeypatch) -> None:
    """Win7 那一半按**函数名**查：DLL 在（bcryptprimitives Win7 自带、synch 转发库打在包里），函数是
    Win8 以后才有的，照样判没过——改回只看 DLL 名，这条就红（2026-10-04 发 0.13.0 前的放行审：
    cryptography 45.0.7 的 _rust.pyd，真 Win7 上 pdfplumber 整个起不来）。"""
    dist = tmp_path / "ERPF-win7"
    (dist / "_internal").mkdir(parents=True)
    for name in ("ucrtbase.dll", "api-ms-win-core-synch-l1-2-0.dll", "_rust.pyd", "lazy.pyd", "fine.pyd"):
        (dist / "_internal" / name).write_bytes(b"MZ")
    table = {
        "_rust.pyd": (["api-ms-win-core-synch-l1-2-0.dll", "bcryptprimitives.dll", "kernel32.dll"], [],
                      [("api-ms-win-core-synch-l1-2-0.dll", "WaitOnAddress"),
                       ("bcryptprimitives.dll", "ProcessPrng"), ("kernel32.dll", "GetProcAddress")], []),
        "lazy.pyd": (["kernel32.dll"], ["kernel32.dll"], [("kernel32.dll", "GetProcAddress")],
                     [("kernel32.dll", "GetSystemTimePreciseAsFileTime")]),
        "fine.pyd": (["kernel32.dll"], [], [("kernel32.dll", "SetDefaultDllDirectories")], []),
    }
    monkeypatch.setattr(vd, "_pe_import_table",
                        lambda path, _pefile: table.get(Path(path).name, ([], [], [], [])))
    errors, warnings, n_pe = vd.dll_closure(dist, "win7")
    assert n_pe == 5
    assert len(errors) == 1 and "_rust.pyd" in errors[0], errors
    assert "WaitOnAddress" in errors[0] and "ProcessPrng" in errors[0], "两个函数都要点名"
    assert any("lazy.pyd" in w and "GetSystemTimePreciseAsFileTime" in w for w in warnings), "延迟导入只记提醒"
    assert not any("fine.pyd" in line for line in errors + warnings), "SetDefaultDllDirectories：Win7 装了 KB2533623 就有"
    errors10, warnings10, _n = vd.dll_closure(dist, "win10")
    assert not any("Win8" in line for line in errors10 + warnings10), "Win10 那一半不按这张名单查"


def test_the_import_table_reader_reads_function_names_from_a_real_pe() -> None:
    """`_pe_import_table` 对真 PE 读得出函数名，`_pe_imports` 与它一致（DLL 闭包与函数名两道查的是同一份导入表）。"""
    pefile = pytest.importorskip("pefile")
    exe = Path(sys.executable)
    imps, dimps, funcs, dfuncs = vd._pe_import_table(exe, pefile)
    assert imps and all(d == d.lower() for d in imps)
    assert funcs and all(isinstance(f, str) and f for _d, f in funcs)
    assert {d for d, _f in funcs} <= set(imps)
    assert all(isinstance(f, str) for _d, f in dfuncs)
    assert vd._pe_imports(exe, pefile) == (imps, dimps)


def test_frozen_selftest_never_touches_the_real_data_root(tmp_path, monkeypatch) -> None:
    """自检把 data_root 指到临时目录（临时 app.yaml 跑完就删）、离屏、临时文件落临时目录；
    跑完包里多出文件要不放行（多出来的会进安装包）。"""
    dist = _fake_built(tmp_path)
    (dist / "_internal" / "config").mkdir()
    seen = {}

    def fake_run(cmd, cwd, env, capture_output, timeout):
        app = Path(cwd) / "_internal" / "config" / "app.yaml"
        seen["app"] = app.read_text(encoding="utf-8")
        seen["env"] = env
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, b"selftest ok: home | menus ok: 1\n", b"")

    monkeypatch.setattr(vd.subprocess, "run", fake_run)
    ok, msg, _secs = vd.run_frozen_selftest(dist)
    assert ok and "selftest ok" in msg
    assert seen["cmd"][1:] == ["--selftest"]
    assert seen["env"]["QT_QPA_PLATFORM"] == "offscreen"
    data_root = seen["app"].split('"')[1]
    assert "erpf-verify-" in data_root and "明言大脑电脑版_data" not in data_root
    assert "erpf-verify-" in seen["env"]["TEMP"]
    assert not (dist / "_internal" / "config" / "app.yaml").exists(), "临时 app.yaml 要删掉"
    assert not Path(data_root).exists(), "临时数据目录要清掉"

    def leaves_a_file(cmd, cwd, env, capture_output, timeout):
        (Path(cwd) / "_internal" / "stray.log").write_text("x", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, b"selftest ok\n", b"")

    monkeypatch.setattr(vd.subprocess, "run", leaves_a_file)
    ok, msg, _secs = vd.run_frozen_selftest(dist)
    assert not ok and "stray.log" in msg


def test_frozen_selftest_fails_on_nonzero_exit_or_missing_marker(tmp_path, monkeypatch) -> None:
    dist = _fake_built(tmp_path)
    for rc, out in ((1, b"selftest ok\n"), (0, b"started\n")):
        monkeypatch.setattr(vd.subprocess, "run",
                            lambda cmd, rc=rc, out=out, **_k: subprocess.CompletedProcess(cmd, rc, out, b""))
        ok, msg, _secs = vd.run_frozen_selftest(dist)
        assert not ok and f"退出码 {rc}" in msg


def test_frozen_selftest_refuses_a_dist_that_already_has_app_yaml(tmp_path) -> None:
    """包里已有 app.yaml = 真配置混进了包：既不能拿它跑自检，也不能覆盖它。"""
    dist = _fake_built(tmp_path)
    cfg = dist / "_internal" / "config"
    cfg.mkdir()
    (cfg / "app.yaml").write_text("data_root: x\n", encoding="utf-8")
    ok, msg, _secs = vd.run_frozen_selftest(dist)
    assert not ok and "app.yaml" in msg
    assert (cfg / "app.yaml").read_text(encoding="utf-8") == "data_root: x\n"


def test_verify_dist_stays_python38_compatible() -> None:
    """Win7 构建机用 Python 3.8 跑它。"""
    src = (ROOT / "tools" / "verify_dist.py").read_text(encoding="utf-8")
    ast.parse(src, feature_version=(3, 8))
    assert "from __future__ import annotations" in src
    for newer in ("removeprefix", "removesuffix", "functools.cache", "is_relative_to", "match "):
        assert newer not in src, newer


# ---------------------------------------------------------------- 发布脚本的参数（零联网）

@pytest.fixture
def no_network(monkeypatch):
    """ssh / scp / 任何 socket 一碰就报错。git 照常（闸门要问本地仓库）。"""
    real_run = subprocess.run
    real_popen = subprocess.Popen

    def guarded_run(cmd, *a, **k):
        if cmd and str(cmd[0]).lower() in ("ssh", "scp"):
            raise AssertionError(f"连了服务器：{cmd[:2]}")
        return real_run(cmd, *a, **k)

    def refuse(*_a, **_k):
        raise AssertionError("开了网络连接")

    def guarded_popen(cmd, *a, **k):
        # subprocess.run 里头也是 Popen：只放 git（评测闸门 tools/eval_gate.py 要 `git diff` 本地仓库，
        # 本机那份评测基准记了提交号之后 --dry-run 就会走到它，2026-11-09 撞到）
        if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]).lower() == "git":
            return real_popen(cmd, *a, **k)
        return refuse()

    monkeypatch.setattr(subprocess, "run", guarded_run)
    monkeypatch.setattr(subprocess, "Popen", guarded_popen)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


def test_publish_release_help_exits_without_doing_anything(no_network, monkeypatch, capsys) -> None:
    import bll.config

    monkeypatch.setattr(bll.config, "load_paths_config",
                        lambda: (_ for _ in ()).throw(AssertionError("--help 不该读发布配置")))
    with pytest.raises(SystemExit) as exc:
        pr.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--dry-run" in out and "--win7" in out and "--allow-dirty" in out


def test_publish_release_help_from_the_command_line() -> None:
    """真从命令行跑一次 --help：退出码 0，打出用法（原先这一下就开始往服务器发）。"""
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "publish_release.py"), "--help"],
                       capture_output=True, timeout=120, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert "--dry-run" in r.stdout.decode("utf-8", "replace")


def test_publish_release_refuses_unknown_arguments(no_network, monkeypatch, capsys) -> None:
    import bll.config

    monkeypatch.setattr(bll.config, "load_paths_config",
                        lambda: (_ for _ in ()).throw(AssertionError("认不出参数就不该往下走")))
    assert pr.main(["--wni7"]) == 2
    assert "--wni7" in capsys.readouterr().out


def test_publish_release_dry_run_opens_no_connection(no_network, monkeypatch, tmp_path, capsys) -> None:
    import bll.config

    setup = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    setup.parent.mkdir()
    setup.write_bytes(b"not a real installer")
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {
        "web_release": {"ssh_target": "root@example", "remote_dir": "/srv/erpf"}})
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    monkeypatch.setattr(pr, "_page_for_all_variants",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("dry-run 不问服务器另一个变体")))
    assert pr.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "没有连服务器" in out and setup.name in out
    assert not setup.with_suffix(".zip").exists(), "dry-run 不打 zip"
    monkeypatch.setattr(pr, "check_build_is_publishable", lambda *_a, **_k: (False, ["脏了"]))
    assert pr.main(["--dry-run"]) == 1, "闸门不过时 dry-run 也要如实返回 1"


def test_publish_resume_help_and_unknown_arguments(no_network, monkeypatch, capsys) -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import publish_resume

    with pytest.raises(SystemExit) as exc:
        publish_resume.main(["--help"])
    assert exc.value.code == 0 and "--dry-run" in capsys.readouterr().out
    assert publish_resume.main(["--bth"]) == 2


def test_publish_resume_dry_run_opens_no_connection(no_network, monkeypatch, tmp_path, capsys) -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import publish_resume

    monkeypatch.setattr(publish_resume, "ROOT", tmp_path)
    monkeypatch.setattr(publish_resume, "VERSION", "9.9.9")
    monkeypatch.setattr(publish_resume, "load_paths_config", lambda: {
        "web_release": {"ssh_target": "root@example", "remote_dir": "/srv/erpf"}})
    monkeypatch.setattr(publish_resume, "Remote",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("dry-run 不建远端")))
    monkeypatch.setattr(publish_resume.pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    (tmp_path / "dist_installer").mkdir()
    for v in ("", "-win7"):
        (tmp_path / "dist_installer" / f"ERPF-Setup-9.9.9{v}.exe").write_bytes(b"x")
    assert publish_resume.main(["--both", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "没有连服务器" in out and "ERPF-Setup-9.9.9-win7.exe" in out


# ---------------------------------------------------------------- git 不抢别人的锁

def test_git_status_calls_do_not_take_optional_locks() -> None:
    """几个会话共用一棵树：`git status` 会顺手刷新索引、抢 .git/index.lock，别人此刻提交就撞上。"""
    for rel in ("ERPF.spec", "ERPF_win7.spec", "tools/publish_release.py", "tools/verify_dist.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert '"git", "--no-optional-locks"' in src, f"{rel} 的 git 调用要带 --no-optional-locks"
    for rel in ("ERPF.spec", "ERPF_win7.spec"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        body = src[src.index("def _git_state"):src.index("_head, _clean, _dirty = _git_state()")]
        assert body.count('run("status", "--porcelain")') == 1, f"{rel}：status 只查一次（两次之间树还会变）"
