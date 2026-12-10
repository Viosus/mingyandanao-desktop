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

from tools.publish_release import VARIANTS, build_download_page, build_manifest, build_zip

ROOT = Path(__file__).resolve().parents[1]
_NOW = datetime(2026, 8, 31, 12, 0, 0)
_SHA = "ab" * 32

# Win10 那份的恒定名（「win10 版本不变」：已经发出去的下载链接一个字都不能动，这里照字面钉住）
LATEST_NAME = "ERPF-Setup-latest.exe"
LATEST_ZIP_NAME = "ERPF-Setup-latest.zip"
LATEST_RAW_NAME = "ERPF-Setup-latest.dat"
MANIFEST_NAME = "ERPF-最新版本.txt"

# 产品线约定：纯文字禁 emoji，网页一样管
_EMOJI = re.compile("[\U0001F000-\U0001FAFF✀-➿☀-⛿]")


def _page(version, size, sha=_SHA, *, zip_=False, keys=("win10",)):
    """出一张下载页。2026-09-09 起页面按「变体 → 事实」的卡片列表拼（Win10/Win7 两张）。"""
    cards = [(VARIANTS[k], {"size": size, "sha": sha, "zip": zip_}) for k in keys]
    return build_download_page(version, _NOW, cards)


def test_example_yaml_has_web_release_keys():
    cfg = yaml.safe_load((ROOT / "config" / "paths.example.yaml").read_text(encoding="utf-8"))
    web = cfg.get("web_release")
    assert isinstance(web, dict), "paths.example.yaml 缺 web_release 段"
    for key in ("ssh_target", "remote_dir", "public_url", "ssh_key"):
        assert key in web, f"web_release 缺 {key}"
        assert str(web[key] or "") == "", f"模板里 {key} 必须留空（真值只进真配置）"


def test_download_page_carries_the_facts():
    page = _page("0.4.1", 73342401)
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
    page = _page("0.5.0", 74052617, zip_=True)
    assert LATEST_ZIP_NAME in page and LATEST_RAW_NAME in page
    assert "保留" in page and "仍然保留" in page      # 两级确认都要写，很多人卡在第二级
    assert "代码签名证书" in page                     # 如实说清为什么被拦，不含糊
    assert ".exe" in page and "文件扩展名" in page    # 改名的办法要给全
    assert "微信" in page and "仍要运行" in page
    assert not _EMOJI.search(page)
    # 没打出 zip 时（打包失败的降级路径）不留死链，但 .dat 那条恒在（它不依赖打包）
    plain = _page("0.5.0", 74052617)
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
    assert publish_release.main([]) == 0
    out = capsys.readouterr().out
    assert "跳过发布" in out
    assert "web_release" in out
    # 本地 / 共享盘取包目录那一路 2026-09-15 整条删了（用户「指向本地目录的配置全不留」）
    assert "release_dir" not in out and not hasattr(publish_release, "_publish_local")


_WEB = {"ssh_target": "root@example", "remote_dir": "/srv/erpf", "public_url": "http://example/erpf/"}


def _fake_setup(tmp_path):
    fake_setup = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    fake_setup.parent.mkdir()
    fake_setup.write_bytes(b"not a real installer")
    return fake_setup


def _record_web(monkeypatch, publish_release) -> list:
    """把真正 scp/ssh 那一步换成记录器：这些用例验的是分路与闸门，不联网。"""
    calls: list = []
    monkeypatch.setattr(publish_release, "_publish_web", lambda *a, **k: (calls.append(a), 0)[1])
    monkeypatch.setattr(publish_release, "_page_for_all_variants", lambda *a, **k: "<html></html>")
    # 签名私钥那一道（2026-10-11）在这几条用例里不是被验的东西：给一把假的，让 main 走得到上传那一步。
    # 真的 fail-closed 行为锁在 tests/test_publish_manifest.py。
    monkeypatch.setattr(publish_release, "load_signing_key", lambda cfg: (b"stub-key", ""))
    monkeypatch.setattr(publish_release, "signed_update_doc",
                        lambda payload, pem: ({"payload": payload, "sig": "stub", "key_id": "stub"}, ""))
    # 评测闸门（2026-11-08）在这几条用例里也不是被验的东西：真的 fail-closed 行为锁在 tests/test_eval_gate.py
    monkeypatch.setattr(publish_release, "_passes_eval_gate", lambda *a, **k: True)
    # 更新公告那一道（2026-12-07）在这几条用例里也不是被验的东西：真的 fail-closed 行为锁在 tests/test_release_notes.py
    monkeypatch.setattr(publish_release, "_passes_notes_gate", lambda *a, **k: (True, ""))
    return calls


def test_partial_web_config_does_not_upload(monkeypatch, capsys, tmp_path):
    """只填了一半的 web_release 不上传（也不猜缺的那半）。release_dir 那条本地路没了，
    所以「只有云端一半配置」= 没有任何发布目标 = 如实跳过。"""
    import bll.config
    from tools import publish_release

    _fake_setup(tmp_path)
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {
        "web_release": {"ssh_target": "root@example", "remote_dir": ""},
    })
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(publish_release, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    calls = _record_web(monkeypatch, publish_release)
    assert publish_release.main([]) == 0
    out = capsys.readouterr().out
    assert "跳过发布" in out and not calls


def test_dirty_build_is_not_published_anywhere(monkeypatch, capsys, tmp_path):
    """闸门拒发时**一个字节都不上传**（2026-09-08）。

    背景：打包读的是工作树不是 commit，谁没提交的改动只要构建那一刻在磁盘上就进了包。
    """
    import bll.config
    from tools import publish_release

    _fake_setup(tmp_path)
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {"web_release": dict(_WEB)})
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(publish_release, "check_build_is_publishable",
                        lambda *_a, **_k: (False, ["构建那一刻工作树不干净：包里可能夹带了没提交的改动。"]))
    monkeypatch.setattr(publish_release.sys, "argv", ["publish_release.py"])
    calls = _record_web(monkeypatch, publish_release)

    assert publish_release.main() == 1
    out = capsys.readouterr().out
    assert "不能发给客户" in out and "什么都没上传" in out
    assert not calls, "拒发时不该调到上传那一步"


def test_allow_dirty_publishes_but_leaves_a_trace(monkeypatch, capsys, tmp_path):
    """逃生口放行，但这次强发必须留痕（否则「用过逃生口」这件事本身无迹可查）。"""
    import bll.config
    from tools import publish_release

    _fake_setup(tmp_path)
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {"web_release": dict(_WEB)})
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(publish_release, "check_build_is_publishable",
                        lambda *_a, **_k: (False, ["构建那一刻工作树不干净。"]))
    # 检查戳那一条 --allow-dirty 放不过（2026-10-04），这里只测「树脏」那一类被放行并留痕
    monkeypatch.setattr(publish_release, "stamp_reasons", lambda *_a, **_k: [])
    monkeypatch.setattr(publish_release.sys, "argv", ["publish_release.py", "--allow-dirty"])
    calls = _record_web(monkeypatch, publish_release)

    assert publish_release.main() == 0
    assert len(calls) == 1, "放行后应当走到上传那一步"
    log = (tmp_path / "dist_installer" / "publish.log").read_text(encoding="utf-8")
    assert "--allow-dirty" in log and "不干净" in log


# ---------------------------------------------------- 两个变体（2026-09-09 用户第 N 条）

def test_win10_names_never_change():
    """「win10 版本不变」的字面要求：Win10 那份的文件名一个字都不能动。

    已经发出去的 `ERPF-Setup-latest.exe` 是恒定下载链接，改了名等于把在用的链接弄断。
    """
    v = VARIANTS["win10"]
    assert v.setup_name("0.5.9") == "ERPF-Setup-0.5.9.exe"
    assert v.latest == LATEST_NAME
    assert v.latest_zip == LATEST_ZIP_NAME
    assert v.latest_raw == LATEST_RAW_NAME
    assert v.manifest == MANIFEST_NAME
    assert v.manifest_json == "ERPF-latest.json"   # 2026-10-11 应用内自动更新读的那份


def test_win7_names_are_all_suffixed_and_never_collide():
    """Win7 那份一律带 -win7 后缀，与 Win10 的四个名字**一个都不撞**——
    两份包在服务器同一个目录里并排放，谁也不覆盖谁。"""
    w10, w7 = VARIANTS["win10"], VARIANTS["win7"]
    w7_names = {w7.setup_name("0.5.9"), w7.latest, w7.latest_zip, w7.latest_raw, w7.manifest, w7.manifest_json}
    w10_names = {w10.setup_name("0.5.9"), w10.latest, w10.latest_zip, w10.latest_raw, w10.manifest,
                 w10.manifest_json}
    assert w7_names & w10_names == set(), "两个变体的文件名撞了，会互相覆盖"
    assert all("-win7" in n for n in w7_names), w7_names
    assert w7.manifest_json == "ERPF-latest-win7.json"


def test_page_lists_both_variants_and_tells_people_how_to_choose():
    """一页列两张卡，并告诉人怎么查自己是什么系统——不能让人靠猜。"""
    page = _page("0.5.9", 104474989, zip_=True, keys=("win10", "win7"))
    assert VARIANTS["win10"].title in page and VARIANTS["win7"].title in page
    assert VARIANTS["win10"].latest in page and VARIANTS["win7"].latest in page
    assert "winver" in page, "要给出查系统版本的办法"
    # Win7 那张卡要点名那个报错，用户一搜就能对上号
    assert "api-ms-win-core-path" in page
    assert not _EMOJI.search(page)


def test_page_omits_a_variant_it_has_no_facts_for():
    """本机没有某个变体的包就不出那张卡——绝不写一个猜来的哈希（铁律 3）。"""
    only10 = _page("0.5.9", 104474989, keys=("win10",))
    assert VARIANTS["win7"].latest not in only10
    assert VARIANTS["win10"].latest in only10


def test_gate_reads_each_variant_own_build_info(monkeypatch, tmp_path):
    """两个变体各查各的 build_info——读错一份就会拿另一个包的构建状态给这个包背书。"""
    from tools import publish_release

    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    for v, head, clean in ((VARIANTS["win10"], "aaaaaaa", True),
                           (VARIANTS["win7"], "bbbbbbb", False)):
        d = tmp_path / "dist" / v.dist_name / "_internal"
        d.mkdir(parents=True)
        (d / "build_info.json").write_text(
            '{"version": "0.5.9", "git_head": "%s", "clean": %s}'
            % (head, "true" if clean else "false"), encoding="utf-8")
        _stamp_passed(d.parent, v.key)       # 两份都过了发布前检查，这条只看 build_info 读没读对
    monkeypatch.setattr(publish_release, "_git",
                        lambda *a: "aaaaaaa" if a[0] == "rev-parse" else "")

    ok10, _ = publish_release.check_build_is_publishable(VARIANTS["win10"])
    ok7, why7 = publish_release.check_build_is_publishable(VARIANTS["win7"])
    assert ok10, "Win10 那份干净且 HEAD 对得上，应当放行"
    assert not ok7 and any("不干净" in r for r in why7), why7


def _stamp_passed(dist, variant_key):
    """给假程序包写一份「发布前检查通过」的戳（2026-10-04 起放行审要认它）。"""
    from tools import verify_dist

    (dist / "ERPF.exe").write_bytes(b"fake exe " + variant_key.encode())
    checks = {k: "ok" for k in ("build_info", "templates", "secrets", "selftest", "dll_closure")}
    verify_dist.write_stamp(dist, verify_dist.make_stamp(dist, variant_key, [], checks))


def test_other_variant_facts_come_from_the_server(monkeypatch, tmp_path):
    """发一个变体时，**另一个变体**的大小/SHA 以服务器上现挂的那份为准。

    2026-09-09 审出来的：原先两张卡都拿本机 dist_installer 现算。发 --win7 时那等于
    用本机文件去描述服务器上的 Win10 包——换台机器发、或清过 dist_installer，
    Win10 那张卡会整个消失（页面上再没有 Win10 的下载入口），或写出对不上的哈希。
    """
    from tools import publish_release as pr

    monkeypatch.setattr(pr, "ROOT", tmp_path)
    (tmp_path / "dist_installer").mkdir()
    win7 = tmp_path / "dist_installer" / "ERPF-Setup-9.9.9-win7.exe"
    win7.write_bytes(b"win7 installer")
    # 本机**没有** Win10 那份——正是会把卡弄丢的情形
    server_sha = "cd" * 32
    monkeypatch.setattr(pr, "_remote_facts",
                        lambda cfg, v: {"size": 104474989, "sha": server_sha, "zip": True}
                        if v.key == "win10" else None)

    page = pr._page_for_all_variants("9.9.9", _NOW, VARIANTS["win7"], None, {})
    assert server_sha in page, "Win10 那张卡应当按服务器上的事实写出来"
    assert VARIANTS["win10"].latest in page, "Win10 的下载入口不能丢"
    assert VARIANTS["win7"].latest in page


def test_missing_everywhere_drops_the_card_but_says_so_loudly(monkeypatch, tmp_path, capsys):
    """服务器问不到、本机也没有 → 不写猜来的哈希（铁律 3），但必须大声说这个入口没了。"""
    from tools import publish_release as pr

    monkeypatch.setattr(pr, "ROOT", tmp_path)
    (tmp_path / "dist_installer").mkdir()
    (tmp_path / "dist_installer" / "ERPF-Setup-9.9.9-win7.exe").write_bytes(b"x")
    monkeypatch.setattr(pr, "_remote_facts", lambda cfg, v: None)

    page = pr._page_for_all_variants("9.9.9", _NOW, VARIANTS["win7"], None, {})
    assert VARIANTS["win10"].latest not in page      # 不编哈希
    out = capsys.readouterr().out
    assert "找不到包" in out or "下载入口" in out, out


# ---- 只留最近两版（2026-09-16 用户「留0.6.12，以后最多只留两版，其他删除」）----
#
# 背景：当天实查服务器，`/opt/erpf/dist` 从 0.4.1 堆到 0.6.12 共 5.8 GiB，发版脚本 /
# cron / 运维文档三处都没有清理动作。判据做成纯函数就是为了能在这里离线锁住——
# 远端只负责列目录与照名删，**能删的名字只可能是 files_to_prune 吐出来的**。

def _dir_listing():
    """还原清理前那份真实目录（含两个变体、恒定名、清单与下载页）。"""
    names = []
    for v in ("0.4.1", "0.4.2", "0.5.7", "0.5.9", "0.6.0", "0.6.1",
              "0.6.2", "0.6.3", "0.6.9", "0.6.10", "0.6.11", "0.6.12"):
        names.append(f"ERPF-Setup-{v}.exe")
        if v not in ("0.4.1", "0.4.2"):          # 这两版当年还没打 zip
            names.append(f"ERPF-Setup-{v}.zip")
    for v in ("0.5.9", "0.6.2", "0.6.11", "0.6.12"):   # Win7 是 0.5.9 才有的，且会落后好几版
        names += [f"ERPF-Setup-{v}-win7.exe", f"ERPF-Setup-{v}-win7.zip"]
    names += [VARIANTS["win10"].latest, VARIANTS["win10"].latest_zip,
              VARIANTS["win10"].latest_raw, VARIANTS["win7"].latest,
              VARIANTS["win7"].latest_zip, VARIANTS["win7"].latest_raw,
              VARIANTS["win10"].manifest, VARIANTS["win7"].manifest, "index.html",
              VARIANTS["win10"].manifest_json, VARIANTS["win7"].manifest_json]   # 2026-10-11 起目录里多这两份
    return names


def test_prune_keeps_the_newest_two_versions_of_each_variant():
    from tools.publish_release import KEEP_VERSIONS, files_to_prune

    assert KEEP_VERSIONS == 2
    names = _dir_listing()
    for key in ("win10", "win7"):
        v = VARIANTS[key]
        left = set(names) - set(files_to_prune(names, v))
        for keep in ("0.6.11", "0.6.12"):
            assert f"ERPF-Setup-{keep}{v.suffix}.exe" in left
            assert f"ERPF-Setup-{keep}{v.suffix}.zip" in left
        # 上一版（这个变体自己的上一版）必须被清掉，否则「只留两版」没生效
        gone = "0.6.10" if key == "win10" else "0.6.2"
        assert f"ERPF-Setup-{gone}{v.suffix}.exe" not in left
        assert f"ERPF-Setup-{gone}{v.suffix}.zip" not in left


def test_prune_sorts_by_version_not_by_string():
    """0.6.10 比 0.6.9 新。按字符串排会把 0.6.9 当成最新的留下、把现役那版删掉。"""
    from tools.publish_release import files_to_prune

    names = [f"ERPF-Setup-{v}.exe" for v in ("0.6.8", "0.6.9", "0.6.10", "0.6.11")]
    assert files_to_prune(names, VARIANTS["win10"]) == [
        "ERPF-Setup-0.6.8.exe", "ERPF-Setup-0.6.9.exe"]


def test_prune_never_touches_the_constant_names_or_the_page():
    """恒定名是下载页那几个按钮真正指向的文件，删了页面当场全断；清单与 index.html 同理。"""
    from tools.publish_release import files_to_prune

    names = _dir_listing()
    doomed = files_to_prune(names, VARIANTS["win10"]) + files_to_prune(names, VARIANTS["win7"])
    for name in doomed:
        assert "latest" not in name, name
        assert name.endswith((".exe", ".zip")), name
    assert "index.html" not in doomed
    assert VARIANTS["win10"].manifest not in doomed
    assert VARIANTS["win7"].manifest not in doomed
    assert VARIANTS["win10"].manifest_json not in doomed      # 自动更新读的清单，删了每台机器都查不到新版
    assert VARIANTS["win7"].manifest_json not in doomed


def test_prune_leaves_the_other_variant_alone():
    """「只碰这个变体自己的文件名」——2026-09-09「win10 版本不变」的同一条口径。

    Win10 的后缀是空串，一不小心就会把 `-win7` 那几份也算进自己的版本序列里；
    而 Win7 常落后好几版（0.5.9 之后直接跳到 0.6.2），按整个目录统一算会把
    Win7 现役那份删掉。
    """
    from tools.publish_release import files_to_prune

    names = _dir_listing()
    assert not [x for x in files_to_prune(names, VARIANTS["win10"]) if "win7" in x]
    assert all("win7" in x for x in files_to_prune(names, VARIANTS["win7"]))
    left = set(names) - set(files_to_prune(names, VARIANTS["win10"]))
    assert "ERPF-Setup-0.5.9-win7.exe" in left, "发 Win10 不该动到 Win7 的包"


def test_prune_is_a_no_op_when_there_is_nothing_old():
    """刚清理过 / 头两次发版：没得删就一个字都不说（别拿噪音填发版日志）。"""
    from tools.publish_release import files_to_prune

    names = ["ERPF-Setup-0.6.12.exe", "ERPF-Setup-0.6.12.zip",
             VARIANTS["win10"].latest, "index.html"]
    assert files_to_prune(names, VARIANTS["win10"]) == []
    assert files_to_prune(names, VARIANTS["win7"]) == []
    # 认不出的文件名一律不动（别人放在同一个目录里的东西）
    assert files_to_prune(["ERPF-Setup-latest.dat", "readme.txt", "ERPF-Setup-.exe"],
                          VARIANTS["win10"]) == []


def test_pruning_is_off_unless_you_ask_for_it(monkeypatch, capsys):
    """清旧包**默认不做**，加 `--prune` 才做（2026-09-17）。

    判据那半（`files_to_prune`）有上面 5 条用例钉着、是纯函数；而真往服务器 `rm`
    的那条路**一次都没跑过**。发一版新包本身就是一次没验过的事，别让同一次发布
    顺带第一次去删服务器上的文件——删错了下载页当场断链，而「没清干净」只是多占地方。

    这条用例锁的是**默认值**：谁想改回默认开，先让 `_prune_remote` 对着真服务器跑过一次。
    """
    from tools import publish_release as pr

    monkeypatch.setattr(pr.sys, "argv", ["publish_release.py"])
    assert pr.prune_enabled() is False
    monkeypatch.setattr(pr.sys, "argv", ["publish_release.py", "--win7", "--prune"])
    assert pr.prune_enabled() is True

    # 没开时**一步都不许往服务器走**：连 ls 都不发（`_ssh_base` 一碰就说明走过了）
    monkeypatch.setattr(pr.sys, "argv", ["publish_release.py"])
    monkeypatch.setattr(pr, "_ssh_base", lambda cfg: (_ for _ in ()).throw(
        AssertionError("清理没开，却还是连了服务器")))
    pr._prune_remote({"remote_dir": "/opt/erpf/dist", "ssh_target": "root@例子"},
                     VARIANTS["win10"])
    assert "没开" in capsys.readouterr().out, "没清就要说一句，别让人以为清过了"
