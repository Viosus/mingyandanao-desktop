"""冒烟测试：依赖可导入、QSS 可加载、离屏自检可跑通。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_third_party_imports() -> None:
    import ezdxf  # noqa: F401
    import httpx  # noqa: F401
    import openpyxl  # noqa: F401
    import pdfplumber  # noqa: F401
    import pydantic  # noqa: F401
    import xlrd  # noqa: F401
    import yaml  # noqa: F401


def test_theme_tokens() -> None:
    sys.path.insert(0, str(ROOT))
    from bll.widgets.theme import ACCENT, THEME_KEYS, tokens

    # 深色那套的底色与退休绿锁值不变；2026-09-24 起缺省是浅色，所以显式取深色那套
    assert tokens("dark")["bg.app"] == "#05070c"
    assert tokens("dark")["brand.green"] == "#27c06b"
    assert tokens("light")["bg.app"].upper() == "#FFFFFF", "浅色正文区照得到是纯白"
    assert set(THEME_KEYS) == {"order", "check", "chat", "dwg"}
    # 2026-09-15 第二轮：四维度并成一支橙（用户报「还是有很多绿色的文字和按键」，
    # 见 theme.py 文件头）。四个键值相同，都是 accent.primary。
    from bll.widgets.theme import DARK
    assert ACCENT["order"] == ACCENT["check"] == ACCENT["chat"] == ACCENT["dwg"] == DARK["accent.primary"]


def test_selftest_offscreen() -> None:
    """离屏建全部页面：QSS 加载、八页构建、退出干净。"""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--selftest"],
        capture_output=True,
        text=True,
        # 显式 utf-8 + replace：不指定就按本地代码页解（本机 cp1252），
        # 子进程输出里只要有一个中文字就 UnicodeDecodeError，proc.stdout 变 None，
        # 测试炸在解码上而不是它要测的东西（2026-09-09 踩到）
        encoding="utf-8",
        errors="replace",
        timeout=120,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    assert "selftest ok" in proc.stdout
    # 菜单闸门：自检必须真的把弹出菜单 exec 一遍（Win7 版就是栽在这条路上）
    assert "menus ok:" in proc.stdout, proc.stdout
    assert "menus ok: 0" not in proc.stdout, "一个菜单都没弹，闸门是空的"


def test_screenshots_are_isolated_from_the_real_database_too() -> None:
    """`--shots` 与 `--selftest` 走的是同一条「把每一页建一遍」的路，必须同样隔离。

    2026-09-11 那次只堵了 `--selftest`，截图这条一直开着：`_take_shots` 把每一页
    `_go` 一遍（深浅两套各一遍），接单页 refresh() 里那条「无号单自动补 LS 号」
    照样写生产库。**凡是验证动作都不许改生产数据**——这条锁的是调用点的守卫条件，
    上面那条锁的是隔离函数本身，两条缺一不可（只锁函数，漏掉调用点照样出事）。
    """
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    body = src.split("def main()", 1)[1]
    guard = body.split("_isolate_db_for_selftest()", 1)[0].rstrip().splitlines()
    guard_if = next(line for line in reversed(guard) if line.strip().startswith("if "))
    assert "selftest" in guard_if and "shots" in guard_if, (
        f"隔离只在 {guard_if.strip()} 下生效，截图那条路会写生产库")


def test_selftest_never_touches_the_real_database() -> None:
    """`--selftest` 必须连临时库，绝不许碰 `<data_root>/erpf.db` 或公司云库。

    2026-09-11 的事故：自检会把每一页建一遍，而接单页 refresh() 里有「没有合同号的单
    自动补 LS 号」这条写操作——一次自检就把云库里 84 张单改了。**验证动作不许改生产数据**。
    这里锁住隔离本身：_isolate_db_for_selftest 把缺省库指到临时目录、并强制 engine=sqlite。
    """
    import main as main_mod
    from bll.store import db as db_mod

    real_path, real_cfg = db_mod.default_db_path, db_mod.load_db_config
    try:
        sandbox = main_mod._isolate_db_for_selftest()      # noqa: SLF001
        assert Path(sandbox).is_dir()
        assert str(db_mod.default_db_path()).startswith(sandbox)
        assert db_mod.load_db_config() == {"engine": "sqlite"}   # 绝不走 MySQL 分流
        # 真实数据盘上的库一个字节都不该被碰
        assert Path(sandbox) != Path(real_path()).parent
    finally:
        db_mod.default_db_path, db_mod.load_db_config = real_path, real_cfg
