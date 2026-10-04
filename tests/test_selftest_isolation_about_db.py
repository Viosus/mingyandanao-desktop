"""关于页的「数据库」那一格不许绕过隔离去开真数据盘上的库（2026-09-25 P9 验收审计查出）。

定位
----
`AboutPanel._db_rows` 原先自己拼路径：`load_app_config()["data_root"] / "erpf.db"`，再直接
`sqlite3.connect`。而两道隔离——自检 / 截图 / 两个 Win7 排查脚本走的 `main._isolate_db_for_selftest`、
pytest 的 `conftest._isolate_real_database`——换掉的都是 `bll.store.db.default_db_path`，
**这一格一道都没盖住**。实测（拦截式探针，真盘一个字节没碰）：`--selftest` 逐页 `_go` 一遍
就打开一次真盘上的 `erpf.db`，截图那条（窗口 show 着）三次，设置页切到「关于」再一次；
pytest 里 `test_pages_offscreen::test_about_page_keeps_data_policy_visible` 这类用例同样每跑一次开一次。
只读，但库是 WAL 模式，打开就会在数据盘上建再删 `-wal` / `-shm`——**验证动作绝不许碰生产数据**
（2026-09-11 自检改了云库 84 个合同号那次的口径，CLAUDE.md 与 memory 反复记的事）。

口径
----
修法是让这一格走 `bll.store.db.default_db_path()`——程序真正开库用的就是它，两道隔离换的也是它。
于是关于页说的库 = 程序实际开的那个库（隔离时就是沙箱那份），不再是另起一份判据。

测试里的「真数据盘」全是临时目录造的假盘（把 `bll.config._CONFIG_DIR` 指到一份假的仓库配置，
里面 app.yaml 的 data_root 指着假盘）——**绝不为了验证去碰真正的数据盘**。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _fake_real_disk(tmp_path: Path, monkeypatch, orders: int = 3) -> Path:
    """造一块「假真盘」：里面一个 WAL 模式、有 N 张单的 erpf.db；再让「真配置」的 data_root 指着它。

    `bll.config._CONFIG_DIR` 换成一份假的仓库配置目录（模板照抄仓库那几份 *.example.yaml，
    app.yaml 自己写），于是凡是照「真配置」去找数据盘的代码，找到的都是这块假盘。
    """
    import bll.config as cfg_mod

    disk = tmp_path / "假真盘"
    disk.mkdir()
    conn = sqlite3.connect(str(disk / "erpf.db"))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY, contract_no TEXT)")
    for i in range(orders):
        conn.execute("INSERT INTO orders(contract_no) VALUES(?)", (f"REAL-{i}",))
    conn.commit()
    conn.close()

    repo_cfg = tmp_path / "假仓库配置"
    repo_cfg.mkdir()
    for p in (ROOT / "config").glob("*.example.yaml"):
        shutil.copy2(p, repo_cfg / p.name)
    (repo_cfg / "app.yaml").write_text(
        f'data_root: "{disk.as_posix()}"\n', encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "_CONFIG_DIR", repo_cfg)
    # conftest 把 `_data_root` 换成了每条用例自己的沙箱（2026-10-04）；这里要的是「照装机那份 app.yaml
    # 认数据盘」的真判据，换回原函数，它读的正是上面那份假仓库配置
    import tests.conftest as conftest

    monkeypatch.setattr(cfg_mod, "_data_root", conftest.REAL_DATA_ROOT_FN)
    assert Path(str(cfg_mod.load_app_config().get("data_root"))) == disk, "假盘没接上"
    assert cfg_mod.data_root() == disk, "假盘没接上"
    return disk


def _snapshot(disk: Path) -> dict:
    return {str(p.relative_to(disk)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(disk.rglob("*"))}


def _spy_sqlite(monkeypatch) -> list:
    """记下每一次 `sqlite3.connect` 开的是哪个文件（照常放行，只记账）。"""
    opened: list = []
    real = sqlite3.connect

    def spy(path, *a, **k):
        opened.append(Path(str(path)))
        return real(path, *a, **k)

    monkeypatch.setattr(sqlite3, "connect", spy)
    return opened


def _under(p: Path, root: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _selftest_isolation(monkeypatch) -> Path:
    """照自检那样隔离；隔离函数直接赋值模块属性，先登记一遍好让 monkeypatch 收尾时换回来。"""
    import bll.config as cfg_mod
    import main as main_mod
    from bll.store import db as db_mod

    monkeypatch.setattr(db_mod, "default_db_path", db_mod.default_db_path)
    monkeypatch.setattr(db_mod, "load_db_config", db_mod.load_db_config)
    monkeypatch.setattr(cfg_mod, "user_config_dir", cfg_mod.user_config_dir)
    monkeypatch.setattr(cfg_mod, "_data_root", cfg_mod._data_root)                # noqa: SLF001
    return Path(main_mod._isolate_db_for_selftest())          # noqa: SLF001


def _rows(rows: list) -> dict:
    return {k: v for k, v in rows}


def test_about_page_under_selftest_isolation_never_opens_the_real_disk(tmp_path, monkeypatch) -> None:
    """隔离之后建关于页、跑它的库计数：假真盘上一个文件都不新增、不变，库一次都没被打开。"""
    from activity.about_activity import AboutActivity, AboutPanel

    disk = _fake_real_disk(tmp_path, monkeypatch)
    before = _snapshot(disk)
    sandbox = _selftest_isolation(monkeypatch)
    try:
        opened = _spy_sqlite(monkeypatch)

        page = AboutActivity()
        page.refresh()                                   # 自检 / 截图摆出这一页时走的就是它
        rows = _rows(AboutPanel._db_rows())              # noqa: SLF001

        touched = [p for p in opened if _under(p, disk)]
        assert not touched, f"关于页绕过隔离打开了「真盘」上的库：{touched}"
        assert _snapshot(disk) == before, "「真盘」上的文件变了"
        assert rows["数据库"].startswith(str(sandbox)), (
            f"关于页说的库不是隔离后的那一个：{rows['数据库']}")
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def test_selftest_isolation_keeps_exports_and_templates_off_the_real_disk(tmp_path, monkeypatch) -> None:
    """导出目录与用户模板目录也落沙箱（2026-09-25 P9）：原先建窗口时设置页、交付页一调
    `export_root()` / `templates_dir()` 就在真数据盘下 mkdir——这台机器上两个目录早就在、是空操作，
    换一台新机器跑自检就会在真盘上凭空建出空目录。"""
    import bll.exports as exports_mod
    import bll.exports_docx as exports_docx_mod
    from activity.deliver_activity import DeliverActivity
    from activity.format_activity import FormatActivity
    from activity.settings_activity import SettingsActivity

    disk = _fake_real_disk(tmp_path, monkeypatch)
    before = _snapshot(disk)
    sandbox = _selftest_isolation(monkeypatch)
    try:
        assert _under(exports_mod.export_root(), sandbox)
        assert _under(exports_docx_mod.templates_dir(), sandbox)
        # 设置页、交付页调 export_root；整理页摆「导出格式」下拉时经 excel_layouts → find_template
        # 调 templates_dir（P9 复核追过调用栈）
        for page in (SettingsActivity(), DeliverActivity(), FormatActivity()):
            page.refresh()
        assert _snapshot(disk) == before, "自检隔离之后，「真盘」上还是多出了东西"
        assert not (disk / "exports").exists() and not (disk / "templates").exists()
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def test_selftest_isolation_keeps_the_inbox_cache_off_the_real_disk(monkeypatch) -> None:
    """AI 收件箱的角标缓存也落沙箱（2026-09-28）：资源页 / 首页一摆卡片就写
    `<data_root>/cache/inbox/orders.json`，当晚一次 `--shots` 真在生产数据盘上建出了这个目录。"""
    from bll.inbox import chip_cache, facts_store

    monkeypatch.setattr(facts_store, "cache_dir", facts_store.cache_dir)
    sandbox = _selftest_isolation(monkeypatch)
    try:
        assert _under(facts_store.cache_dir(), sandbox)
        assert _under(chip_cache._path(), sandbox)                # noqa: SLF001
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def test_about_page_under_pytest_isolation_never_opens_the_real_disk(tmp_path, monkeypatch) -> None:
    """pytest 这边只有 conftest 那道隔离（没走自检的隔离函数），关于页同样不许摸到真盘。"""
    from activity.about_activity import AboutPanel
    from bll.store import db as db_mod

    disk = _fake_real_disk(tmp_path, monkeypatch)
    before = _snapshot(disk)
    opened = _spy_sqlite(monkeypatch)

    panel = AboutPanel()
    panel.refresh()
    rows = _rows(AboutPanel._db_rows())                  # noqa: SLF001

    assert not [p for p in opened if _under(p, disk)], "pytest 里关于页打开了「真盘」上的库"
    assert _snapshot(disk) == before
    assert rows["数据库"].startswith(str(db_mod.default_db_path())), rows["数据库"]


def test_about_page_counts_the_database_the_app_actually_opens(tmp_path, monkeypatch) -> None:
    """关于页的计数读的就是程序开的那个库：隔离时是沙箱那份（1 张单），不是假真盘那份（3 张单）。"""
    from activity.about_activity import AboutPanel
    from bll.store import db as db_mod

    _fake_real_disk(tmp_path, monkeypatch, orders=3)
    sandbox = _selftest_isolation(monkeypatch)
    try:
        conn = db_mod.connect()
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES(?, ?)", ("LS-TEST-1", "测试客户"))
        conn.commit()
        conn.close()

        rows = _rows(AboutPanel._db_rows())              # noqa: SLF001
        assert rows["数据库"] == str(db_mod.default_db_path())
        assert "订单 1" in rows["库内容"], rows
        assert "订单 3" not in rows["库内容"], "数的是假真盘上那份"
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def test_about_page_does_not_build_its_own_database_path() -> None:
    """源码层再钉一道：关于页不许自己拼 `<data_root>/erpf.db`（那样就又绕开了隔离）。"""
    src = (ROOT / "activity" / "about_activity.py").read_text(encoding="utf-8")
    code = "\n".join(line.split("#", 1)[0] for line in src.splitlines())
    assert '"erpf.db"' not in code and "'erpf.db'" not in code
    assert 'get("data_root")' not in code and "get('data_root')" not in code
    assert "default_db_path()" in code
