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
    from bll.widgets.theme import tokens

    # 两套的页面底锁值：2026-10-12 换成拂晓蓝 + Slate 之后是 Radix slate 的第一 / 第二档
    # （深色 slate-2 #18191B、浅色 slate-1 #FCFCFD，见 theme.py 文件头）；2026-09-24 起缺省是浅色，所以显式取深色那套。
    # 退休绿 brand.green 原先也在这里锁值，2026-10-04 随 D15 从主题表里删了（不许再有：test_theme_tokens）
    assert tokens("dark")["bg.app"] == "#18191B"
    assert "brand.green" not in tokens("dark")
    assert tokens("light")["bg.app"].upper() == "#FCFCFD", "浅色页面底是 slate-1"
    # 2026-09-15 第二轮：四维度并成一支（用户报「还是有很多绿色的文字和按键」，见 theme.py 文件头）。
    # 四个维度键原先值都等于 accent.primary、只为 QSS 兼容留着；2026-10-04 第五波 QSS 改写完连键一起删了
    # （不许回来：test_retired_tokens_gone）。ACCENT / THEME_KEYS 两个导出同日更早删了（零调用）。
    for mode in ("dark", "light"):
        t = tokens(mode)
        assert t["accent.primary"]
        assert not {f"accent.{k}" for k in ("order", "check", "chat", "dwg")} & set(t)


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
    # 自绘标题栏（2026-09-28 真无边框）：最大化、还原、最小化三下真点过（关闭键不点）
    assert "caption ok: 3" in proc.stdout, proc.stdout
    # 工作区左右分屏（2026-09-28 第三轮第 1 条）：摆左半、开 AI 栏自动取消、摆右半、开到单独窗口、
    # 收回右半、取消分屏，五步真走过
    assert "split ok: 5" in proc.stdout, proc.stdout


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
    import bll.config as cfg_mod
    import main as main_mod
    from bll.store import db as db_mod

    real_path, real_cfg = db_mod.default_db_path, db_mod.load_db_config
    real_dir = cfg_mod.user_config_dir
    try:
        sandbox = main_mod._isolate_db_for_selftest()      # noqa: SLF001
        assert Path(sandbox).is_dir()
        assert str(db_mod.default_db_path()).startswith(sandbox)
        assert db_mod.load_db_config() == {"engine": "sqlite"}   # 绝不走 MySQL 分流
        # 真实数据盘上的库一个字节都不该被碰
        assert Path(sandbox) != Path(real_path()).parent
    finally:
        db_mod.default_db_path, db_mod.load_db_config = real_path, real_cfg
        cfg_mod.user_config_dir = real_dir


def test_selftest_pins_the_model_to_mock(monkeypatch) -> None:
    """自检 / 截图 / Win7 两关隔离之后，模型配置一律带 mock 旗（2026-10-12 发 0.17.0 前跑 Win7 弹窗关查出：沙箱里没有
    llm.yaml、退回仓库模板，知识库「AI 规矩」页签一刷新就起规则体检线程，拿模板里的占位 key 真往模型服务发了一次请求）。
    这里先把 conftest 那道会话级 mock 换成一份「没开 mock」的配置，再调隔离——不换的话这条永远是绿的。"""
    import bll.config as cfg_mod
    import main as main_mod
    from bll.ai import llm_client
    from bll.store import db as db_mod

    monkeypatch.setattr(llm_client, "load_llm_config", lambda: {"mock": False, "text": {"model": "qwen3.8-max"}})
    real_path, real_cfg = db_mod.default_db_path, db_mod.load_db_config
    real_dir = cfg_mod.user_config_dir
    try:
        main_mod._isolate_db_for_selftest()      # noqa: SLF001
        cfg = llm_client.load_llm_config()
        assert cfg.get("mock") is True, "自检隔离之后模型没钉成 mock"
        assert (cfg.get("text") or {}).get("model") == "qwen3.8-max", "配置照读，只钉 mock 旗"
        main_mod._isolate_db_for_selftest()      # noqa: SLF001 - 再调一次不许一层层套下去
        assert getattr(llm_client.load_llm_config, "_selftest_mock", False)
    finally:
        db_mod.default_db_path, db_mod.load_db_config = real_path, real_cfg
        cfg_mod.user_config_dir = real_dir


def test_selftest_never_writes_the_real_ui_config() -> None:
    """自检 / --shots / 探针存眼睛位置、切视图，只许写沙箱里那份 ui.yaml（2026-09-25 事故：
    只隔离了库，真 ui.yaml 先被写进 `cards.view: rows`、后被一个探针覆盖成 `eye: offset: [.inf, 0]`）。
    读的仍是用户那份的副本——自检要照得见真配置上的毛病。"""
    import bll.config as cfg_mod
    import main as main_mod
    from bll.store import db as db_mod

    real_path, real_cfg = db_mod.default_db_path, db_mod.load_db_config
    real_dir = cfg_mod.user_config_dir
    user_ui = real_dir() / "ui.yaml"                     # 这里的「真」是 conftest 给的沙箱
    user_ui.parent.mkdir(parents=True, exist_ok=True)
    user_ui.write_text("theme: dark\nfont_scale: 1.15\n", encoding="utf-8")
    try:
        sandbox = main_mod._isolate_db_for_selftest()      # noqa: SLF001
        assert str(cfg_mod.user_config_dir()).startswith(sandbox)
        assert cfg_mod.load_ui_config().get("font_scale") == 1.15, "读的是用户那份的副本"
        cfg_mod.update_ui_config(cards={"view": "rows"})
        assert "rows" not in user_ui.read_text(encoding="utf-8"), "写进了用户那份真配置"
    finally:
        db_mod.default_db_path, db_mod.load_db_config = real_path, real_cfg
        cfg_mod.user_config_dir = real_dir
