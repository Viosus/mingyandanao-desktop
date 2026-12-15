"""「数据盘在哪」只认一处：`bll.config.data_root()`（2026-10-04 卡顿与瘦身 W20）。

定位
----
在此之前「数据盘在哪」有三份判据：
- `bll.config._data_root()`：只看**安装目录**那份 `config/app.yaml`（设置页的连接诊断、`connection_status`、
  十几处调用方用的是它）；
- 八处 `load_app_config().get("data_root") or "D:/明之言ERPF系统_data"`（单机库、图纸缓存、归档目录、
  导出目录、用户模板目录、取件路径重定位、设置页那一格）：`load_app_config` **先看数据盘上的
  `<data_root>/config/app.yaml`**——人手放一份进去，库、图纸缓存、归档目录就悄悄挪到别处，而
  `connection_status` 与设置页说的还是安装目录那一份（同 2026-09-11「静默退回空库」那一族）；
- 账号那边自带一个读 app.yaml 的小 loader 和一份缺省盘符（凭据位置）。

于是隔离（自检 / 截图 / pytest / 探针）得逐个模块去换，漏一个就是验证动作写进生产数据盘
——实测：自检隔离之后两份判据都还指着真盘；`test_oda_real` 真往真盘的 `cache/dxf` 写过。

口径（这里锁的）
----------------
1. 数据盘上手放一份 app.yaml 指向别处：每一个消费方照旧落在安装目录那份说的数据盘上。
2. 换 `bll.config._data_root` 一处，每一个消费方都跟着走（换 `data_root` 也一样——有用例换的是它）。
3. 自检隔离（`main._isolate_db_for_selftest`）之后每一个消费方都在沙箱里；真跑一次 `--selftest`
   子进程，「真数据盘」上一个文件都不多、不变。
4. YAML 解析用 libyaml（`CSafeLoader`），随包的模板上与纯 Python 的 SafeLoader 结果逐份相同；没有时退回后者。
   人手改的文件两边有出入（Tab、文件中间的 BOM），出入钉在用例里，免得「结果相同」被说过头；
   数据盘 auth.yaml 借了更宽的那一版之后，`enabled` 不是布尔照旧判坏。

这里的「真数据盘」「安装目录」全是临时目录造的（把 `bll.config._CONFIG_DIR` 指到一份假的仓库配置）
——**绝不为了验证去碰真正的数据盘**。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _real_resolvers(monkeypatch) -> None:
    """把 conftest 换掉的三个原函数换回来——这里要测的正是它们的判据。"""
    import bll.config as cfg_mod
    import bll.store.db as db_mod
    import tests.conftest as conftest

    monkeypatch.setattr(cfg_mod, "_data_root", conftest.REAL_DATA_ROOT_FN)
    monkeypatch.setattr(cfg_mod, "user_config_dir", conftest.REAL_FNS["user_config_dir"])
    monkeypatch.setattr(db_mod, "default_db_path", conftest.REAL_FNS["default_db_path"])


def _fake_install(tmp_path: Path, monkeypatch) -> Path:
    """一份假的安装目录配置：模板照抄仓库那几份 *.example.yaml，app.yaml 的 data_root 指着假的「数据盘」。"""
    import bll.config as cfg_mod

    disk = tmp_path / "装机数据盘"
    disk.mkdir()
    repo_cfg = tmp_path / "装机配置"
    repo_cfg.mkdir()
    for p in (ROOT / "config").glob("*.example.yaml"):
        shutil.copy2(p, repo_cfg / p.name)
    (repo_cfg / "app.yaml").write_text(f'data_root: "{disk.as_posix()}"\n', encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "_CONFIG_DIR", repo_cfg)
    _real_resolvers(monkeypatch)
    assert cfg_mod.data_root() == disk, "假的装机配置没接上"
    return disk


def _consumers() -> dict:
    """每一个从数据盘派生路径的地方，此刻各自说数据盘在哪（取的是父目录 / 数据盘那一级）。"""
    import bll.config as cfg_mod
    import bll.exports as exports_mod
    import bll.exports_docx as exports_docx_mod
    from bll.auth import service as auth_service
    from bll.dwg import service as dwg_service
    from bll.sources import importer
    from bll.store import db as db_mod
    from bll.store import deletes

    return {
        "data_root": cfg_mod.data_root(),
        "data_path": cfg_mod.data_path("x").parent,
        "user_config_dir": cfg_mod.user_config_dir().parent,
        "单机库": db_mod.default_db_path().parent,
        "图纸缓存": dwg_service._cache_root().parent,                     # noqa: SLF001
        "归档目录(导入)": importer._archive_root().parent,                # noqa: SLF001
        "归档目录(删除)": deletes._archive_root().parent,                 # noqa: SLF001
        "导出目录": exports_mod.export_root().parent,
        "用户模板目录": exports_docx_mod.templates_dir().parent,
        "凭据位置": auth_service.credential_path({"enabled": False}).parent.parent,
    }


def _all_at(where: Path) -> None:
    got = _consumers()
    wrong = {k: v for k, v in got.items() if Path(v) != where}
    assert not wrong, f"这些地方说的数据盘不是 {where}：{wrong}"


# ---------------------------------------------------------------- 1. 数据盘上的 app.yaml 挪不动它

def test_a_hand_placed_app_yaml_on_the_data_disk_moves_nothing(tmp_path, monkeypatch) -> None:
    """数据盘上人手放一份 app.yaml 指向别处：`load_app_config` 读到的是它（别的段照旧要从那儿读），
    但库、图纸缓存、归档、导出、模板、凭据——每一个都还在安装目录那份说的数据盘上。"""
    import bll.config as cfg_mod

    disk = _fake_install(tmp_path, monkeypatch)
    elsewhere = tmp_path / "别处"
    (disk / "config").mkdir()
    (disk / "config" / "app.yaml").write_text(f'data_root: "{elsewhere.as_posix()}"\n', encoding="utf-8")
    assert Path(cfg_mod.load_app_config()["data_root"]) == elsewhere, "陷阱没布上"

    _all_at(disk)
    assert not elsewhere.exists(), "别处被建出来了"


def test_relocating_an_old_path_uses_the_install_data_root(tmp_path, monkeypatch) -> None:
    """取件路径重定位（`blobs._relocated`）同样照安装目录那份认数据盘。"""
    from bll.store import blobs

    disk = _fake_install(tmp_path, monkeypatch)
    (disk / "config").mkdir()
    (disk / "config" / "app.yaml").write_text(
        f'data_root: "{(tmp_path / "别处").as_posix()}"\n', encoding="utf-8")
    (disk / "exports").mkdir()
    (disk / "exports" / "提料单.xlsx").write_bytes(b"X")

    stale = rf"Z:\{disk.name}\exports\提料单.xlsx"
    assert Path(blobs._relocated(stale)) == disk / "exports" / "提料单.xlsx"     # noqa: SLF001


def test_the_settings_page_shows_the_data_root_and_database_in_use(tmp_path, monkeypatch) -> None:
    """设置页「数据存放」那几格说的就是程序在用的那一份：数据盘、库都与 `data_root()` / `default_db_path()` 一致。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    import activity.settings_activity as settings_mod
    from bll.store import db as db_mod

    disk = _fake_install(tmp_path, monkeypatch)
    (disk / "config").mkdir()
    (disk / "config" / "app.yaml").write_text(
        f'data_root: "{(tmp_path / "别处").as_posix()}"\n', encoding="utf-8")
    page = settings_mod.SettingsActivity()
    seen: list = []
    monkeypatch.setattr(settings_mod, "_fill_grid", lambda grid, rows, **k: seen.append(dict(rows)))
    page._refresh_advanced()                                       # noqa: SLF001
    rows = seen[-1]
    assert rows["数据根目录"].startswith(str(disk)), rows
    assert rows["数据库"].startswith(str(db_mod.default_db_path())), rows
    assert str(db_mod.default_db_path()).startswith(str(disk))


# ---------------------------------------------------------------- 2. 换一处，全跟着走

def test_patching_data_root_once_redirects_every_consumer(tmp_path, monkeypatch) -> None:
    import bll.config as cfg_mod

    _fake_install(tmp_path, monkeypatch)
    box = tmp_path / "沙箱"
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: box)
    _all_at(box)


def test_patching_the_public_data_root_also_redirects_every_consumer(tmp_path, monkeypatch) -> None:
    """有用例换的是 `bll.config.data_root`（不是带下划线那个）：消费方都在调用时现查它，一样跟着走。"""
    import bll.config as cfg_mod

    _fake_install(tmp_path, monkeypatch)
    box = tmp_path / "沙箱"
    monkeypatch.setattr(cfg_mod, "data_root", lambda: box)
    got = _consumers()
    got.pop("user_config_dir")             # 它走 `_data_root`（文件头口径），不在这一条的射程里
    assert all(Path(v) == box for v in got.values()), got


# ---------------------------------------------------------------- 2.5 没配过的机器：老盘符有数据才沿用（2026-11-21）

def test_an_unconfigured_machine_gets_a_local_default(tmp_path, monkeypatch) -> None:
    """新机器没跑配置向导（没有 app.yaml）、老缺省盘符里也没有数据：数据盘根换 %LOCALAPPDATA% 下的本机缺省，
    不再指着 D:/明之言ERPF系统_data（2026-11-21 用户报新电脑登录「存不进数据目录」、广泛存在）。"""
    import bll.config as cfg_mod

    repo_cfg = tmp_path / "装机配置"
    repo_cfg.mkdir()
    (repo_cfg / "app.example.yaml").write_text('data_root: "D:/明之言ERPF系统_data"\n', encoding="utf-8")
    local = tmp_path / "Local"
    local.mkdir()
    monkeypatch.setattr(cfg_mod, "_CONFIG_DIR", repo_cfg)
    monkeypatch.setattr(cfg_mod, "_has_any_data", lambda path: False)
    monkeypatch.setattr(cfg_mod, "_local_default_root", lambda: local / "明言大脑电脑版_data")
    _real_resolvers(monkeypatch)
    assert cfg_mod.data_root() == local / "明言大脑电脑版_data"


def test_the_historical_default_keeps_machines_that_have_data_there(tmp_path, monkeypatch) -> None:
    """老盘符 D:/明之言ERPF系统_data 里已经有数据（老装机没用向导、数据一直在那儿）：照旧用它，
    不静默换成一份新库（2026-09-11 口径）。"""
    import bll.config as cfg_mod

    repo_cfg = tmp_path / "装机配置"
    repo_cfg.mkdir()
    (repo_cfg / "app.example.yaml").write_text('data_root: "D:/明之言ERPF系统_data"\n', encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "_CONFIG_DIR", repo_cfg)
    monkeypatch.setattr(cfg_mod, "_has_any_data", lambda path: True)
    monkeypatch.setattr(cfg_mod, "_local_default_root", lambda: tmp_path / "不该用")
    _real_resolvers(monkeypatch)
    assert cfg_mod.data_root() == Path("D:/明之言ERPF系统_data")


def test_a_configured_app_yaml_still_wins_even_if_the_drive_is_missing(tmp_path, monkeypatch) -> None:
    """装机配过的 app.yaml 指着一个不存在的盘符：照旧照用、照实报（不静默换本机缺省——2026-09-11 口径）。"""
    import bll.config as cfg_mod

    repo_cfg = tmp_path / "装机配置"
    repo_cfg.mkdir()
    (repo_cfg / "app.example.yaml").write_text('data_root: "D:/明之言ERPF系统_data"\n', encoding="utf-8")
    (repo_cfg / "app.yaml").write_text('data_root: "Z:/选过的数据盘"\n', encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "_CONFIG_DIR", repo_cfg)
    monkeypatch.setattr(cfg_mod, "_has_any_data", lambda path: False)
    monkeypatch.setattr(cfg_mod, "_local_default_root", lambda: tmp_path / "不该用")
    _real_resolvers(monkeypatch)
    assert cfg_mod.data_root() == Path("Z:/选过的数据盘")


def test_no_module_resolves_data_root_on_its_own() -> None:
    """源码层再钉一道：业务代码里不许再出现 `get("data_root")` 与缺省盘符的副本。
    `bll/config.py`（唯一那一份）与账号那边（cfg 里只认安装目录那份 auth.yaml 的 `data_root`）除外。"""
    offenders = []
    for folder in ("bll", "activity", "ui"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel == "bll/config.py":
                continue
            code = "\n".join(line.split("#", 1)[0] for line in
                             path.read_text(encoding="utf-8-sig").splitlines())
            if 'load_app_config().get("data_root")' in code or "app_cfg.get(\"data_root\")" in code:
                offenders.append(f"{rel}: load_app_config()['data_root']")
            if '"D:/明之言ERPF系统_data"' in code:
                offenders.append(f"{rel}: 缺省盘符副本")
    assert not offenders, "\n".join(offenders)


# ---------------------------------------------------------------- 3. 自检隔离

def _selftest_isolation(monkeypatch) -> Path:
    """照自检那样隔离；隔离函数直接赋值模块属性，先登记一遍好让 monkeypatch 收尾时换回来。"""
    import bll.config as cfg_mod
    import bll.exports as exports_mod
    import bll.exports_docx as exports_docx_mod
    import main as main_mod
    from bll.inbox import facts_store
    from bll.store import db as db_mod
    from bll.todos import local_store

    for mod, name in ((db_mod, "default_db_path"), (db_mod, "load_db_config"),
                      (cfg_mod, "user_config_dir"), (cfg_mod, "_data_root"),
                      (exports_mod, "export_root"), (exports_docx_mod, "templates_dir"),
                      (facts_store, "cache_dir"), (local_store, "path")):
        monkeypatch.setattr(mod, name, getattr(mod, name))
    return Path(main_mod._isolate_db_for_selftest())                   # noqa: SLF001


def test_selftest_isolation_puts_every_consumer_in_the_sandbox(tmp_path, monkeypatch) -> None:
    disk = _fake_install(tmp_path, monkeypatch)
    sandbox = _selftest_isolation(monkeypatch)
    try:
        _all_at(sandbox)
        assert not any(disk.iterdir()), "隔离之后「真盘」上多出了东西"
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*"))}


def test_a_selftest_run_leaves_the_data_disk_untouched(tmp_path) -> None:
    """真跑一次 `--selftest`（子进程、离屏），装机配置指着一块假的「真数据盘」：跑完那块盘上
    一个文件都不多、不少、不变（ui.yaml 是被读的，库在那儿也不许被打开写）。"""
    disk = tmp_path / "真数据盘"
    (disk / "config").mkdir(parents=True)
    (disk / "config" / "ui.yaml").write_text("theme: light\n", encoding="utf-8")
    (disk / "erpf.db").write_bytes(b"")
    repo_cfg = tmp_path / "装机配置"
    repo_cfg.mkdir()
    for p in (ROOT / "config").glob("*.example.yaml"):
        shutil.copy2(p, repo_cfg / p.name)
    # 装机配置里随包的提示词也在（spec / iss 按 `config/prompt_*.md` 通配打包）：自检的新手引导那一关
    # （`selftest_tour_pass`）要读 `prompt_tour.md`，缺了就按契约抛——那正是它要逮的打包漏项，不是这条用例要测的
    for p in (ROOT / "config").glob("prompt_*.md"):
        shutil.copy2(p, repo_cfg / p.name)
    (repo_cfg / "app.yaml").write_text(f'data_root: "{disk.as_posix()}"\n', encoding="utf-8")
    before = _snapshot(disk)

    boot = (
        "import socket, sys; from pathlib import Path\n"
        # 验证动作不联网：只放行本机回环（Qt 离屏用不着网，模型 / 账号 / 明言大脑服务器一律不许去）
        "_conn = socket.socket.connect\n"
        "def _local_only(self, addr, *a):\n"
        "    host = addr[0] if isinstance(addr, tuple) else str(addr)\n"
        "    if host not in ('127.0.0.1', '::1', 'localhost'):\n"
        "        raise OSError('selftest probe: no network')\n"
        "    return _conn(self, addr, *a)\n"
        "socket.socket.connect = _local_only\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "import bll.config as c\n"
        f"c._CONFIG_DIR = Path({str(repo_cfg)!r})\n"
        f"assert c.data_root() == Path({str(disk)!r}), c.data_root()\n"
        "sys.argv = ['main.py', '--selftest']\n"
        "import main\n"
        "main.main()\n"
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", TEMP=str(tmp_path / "tmp"),
               TMP=str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    proc = subprocess.run([sys.executable, "-c", boot], capture_output=True, encoding="utf-8",
                          errors="replace", timeout=180, cwd=str(tmp_path), env=env)
    assert proc.returncode == 0, (proc.stdout[-2000:], proc.stderr[-4000:])
    assert "selftest ok" in proc.stdout, proc.stdout[-2000:]
    assert _snapshot(disk) == before, "自检在「真数据盘」上留下了东西"


# ---------------------------------------------------------------- 4. 解析器

def test_yaml_uses_libyaml_when_present_and_gives_identical_results() -> None:
    import bll.config as cfg_mod

    expected = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    assert cfg_mod._YAML_LOADER is expected                              # noqa: SLF001
    for p in sorted((ROOT / "config").glob("*.example.yaml")):
        text = p.read_text(encoding="utf-8")
        assert yaml.load(text, Loader=cfg_mod._YAML_LOADER) == yaml.safe_load(text), p.name  # noqa: SLF001


def test_yaml_falls_back_to_the_pure_python_loader(tmp_path, monkeypatch) -> None:
    """哪个构建里没有 libyaml（`yaml.CSafeLoader` 不存在）：照样读得出来。

    不 reload 模块（那会把 conftest 换掉的 `_data_root` 等一并冲回真函数）：判据那一句按源码钉住，
    读法换成纯 Python 那一版再读一遍。"""
    import bll.config as cfg_mod

    src = (ROOT / "bll" / "config.py").read_text(encoding="utf-8")
    assert '_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)' in src
    monkeypatch.setattr(cfg_mod, "_YAML_LOADER", yaml.SafeLoader)
    f = tmp_path / "x.yaml"
    f.write_text("a: 1\nb: [甲, 乙]\n", encoding="utf-8")
    assert cfg_mod._read_yaml_file(f) == {"a": 1, "b": ["甲", "乙"]}       # noqa: SLF001


@every_row("bad", [b": : : not yaml", b"", b"- 1\n- 2\n", b"enabled:\n"])
def test_auth_still_treats_an_unreadable_data_disk_auth_yaml_as_broken(tmp_path, monkeypatch, bad) -> None:
    """账号配置借 `_read_yaml_file` 之后，「下发过但读不出」照旧按未登录处理，不退回单机 admin。"""
    import bll.config as cfg_mod
    from bll.auth import service

    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "auth.yaml").write_text("enabled: false\n", encoding="utf-8")
    sent = tmp_path / "data" / "config"
    sent.mkdir(parents=True)
    (sent / "auth.yaml").write_bytes(bad)
    monkeypatch.setattr(service, "_CONFIG_DIR", installed)
    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: sent)
    conf = service.load_auth_config()
    assert conf.get("enabled") is True and conf.get(service.BROKEN_KEY)


_TAB = "\t"
_BOM = "﻿"


def test_where_libyaml_and_the_pure_loader_differ_is_pinned() -> None:
    """复核同日：「结果相同」只对模板成立。人手改的文件里 Tab 那几种 libyaml 读得出、纯 Python 那版抛错；
    文件中间夹 BOM 反过来。哪天两边对齐了（或换了解析器），这条红了就去改 `bll/config.py` 那段说明。"""
    if not hasattr(yaml, "CSafeLoader"):
        pytest.skip("这个构建里没有 libyaml，两边是同一个解析器")
    for text in (f"a:{_TAB}b\n", f"a: b{_TAB}\n", f"a: 1{_TAB}# x\n", f"a: [1,{_TAB}2]\n"):
        with pytest.raises(yaml.YAMLError):
            yaml.load(text, Loader=yaml.SafeLoader)
        assert yaml.load(text, Loader=yaml.CSafeLoader)
    mid_bom = f"a: 1\n{_BOM}b: 2\n"
    assert yaml.load(mid_bom, Loader=yaml.SafeLoader) == {"a": 1, f"{_BOM}b": 2}
    with pytest.raises(yaml.YAMLError):
        yaml.load(mid_bom, Loader=yaml.CSafeLoader)
    head_bom = f"{_BOM}a: 1\n"
    assert yaml.load(head_bom, Loader=yaml.SafeLoader) == yaml.load(head_bom, Loader=yaml.CSafeLoader) == {"a": 1}


@every_row("text", [f"enabled:{_TAB}\n", f"enabled:{_TAB}yes please\n",
                                  f"enabled: true{_TAB}\nbase_url:{_TAB}\n"])
def test_a_tabbed_data_disk_auth_yaml_still_needs_a_bool_enabled(tmp_path, monkeypatch, text) -> None:
    """libyaml 对 Tab 更宽：原先整份判坏的 auth.yaml 现在读得出来——读出来之后照旧要过「enabled 是布尔」
    那道闸，读不出布尔就按坏文件（未登录），绝不退回单机 admin；读得出布尔 true 的照常启用。"""
    import bll.config as cfg_mod
    from bll.auth import service

    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "auth.yaml").write_text("enabled: false\n", encoding="utf-8")
    sent = tmp_path / "data" / "config"
    sent.mkdir(parents=True)
    (sent / "auth.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(service, "_CONFIG_DIR", installed)
    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: sent)
    conf = service.load_auth_config()
    assert conf.get("enabled") is True, "Tab 让数据盘那份读出来之后退回了单机"
    expect_broken = not text.startswith("enabled: true")
    assert bool(conf.get(service.BROKEN_KEY)) is expect_broken
