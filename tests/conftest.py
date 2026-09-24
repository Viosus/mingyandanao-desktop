"""全局测试护栏：**任何测试都不许写到真实数据盘**。

2026-08-28 踩到的：眼睛助手的拖动测试没打桩，松手时 `_save_position()` 真把
`corner=tr` 写进了开发机的 `<data_root>/config/ui.yaml`。测试改掉开发者自己的
配置是很隐蔽的伤害——下次启动应用发现眼睛跑到别的角上，谁也想不到是跑测试跑的。

所以在这里统一把「程序可写的配置目录」重定向到临时目录。需要验证真实写入行为的
测试自己 monkeypatch 回去即可（`bll.config._save_yaml` 的原子写逻辑仍受
`test_config_write` 覆盖，那套测试本来就用的临时路径）。

**只挡写、不挡读**：读配置仍走正常路径（读的是 `*.example.yaml` 兜底），
否则一堆测试拿不到缺省值。

2026-09-06 同一类伤害又抓到一次，这回是**库**：真库里躺着 24 条 pytest 临时目录的导出档案
（详见 `_isolate_real_database`）。于是把 `db.connect()` 的缺省库也一并重定向到临时目录。
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_user_config(tmp_path_factory, monkeypatch):
    """把可写配置目录指到临时路径，隔离掉对真实 ui.yaml 的写入。"""
    import bll.config as cfg_mod

    sandbox = tmp_path_factory.mktemp("user_config")
    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: Path(sandbox))
    yield


@pytest.fixture(autouse=True)
def _isolate_real_database(tmp_path_factory, monkeypatch):
    """`db.connect()` 不带路径时落到临时库，绝不碰真实数据盘上的 erpf.db。

    2026-09-06 抓到的：真库 `files` 表 25 行里 24 行是 pytest 临时目录里的 docx——
    tests/test_forms.py 那几个 docx 用例只打桩了 `templates_dir` / `exports_dir`，
    没打桩落库那一步，`exports_docx.render_form_docx` 里的 `register_export` 就顺着
    `db.connect()` 写进了开发机的真库。文件本身在 tmp 里，跑完就没了，库里却留下 24 条
    指向不存在路径的档案——同 ui.yaml 那次，是很隐蔽的伤害。

    顺带把引擎钉死成 sqlite：开发机一旦有了 `db.yaml`（共库口令下发之后就会有），
    `connect()` 会按 `database.engine` 去连公司 RDS——**测试绝不能连生产库**。
    需要验证真实路径 / MySQL 分流的测试自己 monkeypatch 回去即可。
    """
    import bll.store.db as db_mod

    sandbox = tmp_path_factory.mktemp("real_db")
    monkeypatch.setattr(db_mod, "default_db_path", lambda: Path(sandbox) / "erpf.db")
    monkeypatch.setattr(db_mod, "load_db_config", lambda: {"engine": "sqlite"})
    yield


@pytest.fixture(autouse=True)
def _isolate_blob_cache(tmp_path_factory, monkeypatch):
    """取件缓存落临时目录，绝不写进开发机的 `<data_root>/cache/blobs/`。

    2026-09-12 当场又抓到一次，是同一类伤害的第三回：读取口径改成「云端为真、本机是缓存」之后，
    `blobs.materialize` 会把取回的字节落进 `<data_root>/cache/blobs/<桶名>/<对象键>`，
    而 `cache_root()` 走的是真实 `data_root()`——于是 `test_oss_blobs.py` 跑一遍，
    开发机数据盘上就多出一个 `erpf-private-test` 桶目录。更阴的是**它会让下一次跑变绿得不对**：
    缓存按内容寻址，键在每次跑里都一样，第二遍就直接命中上一遍留下的缓存、
    根本不走下载那条路，「已从云端取回」那句断言便扑空了（实测就是这么红的）。

    要验证真实缓存位置的测试自己 monkeypatch `bll.config.data_root` 回去即可
    ——这里换掉的是 `blobs.cache_root`，**桶名分目录照旧生效**，隔离不掩盖那条口径。
    """
    import bll.store.blobs as blobs_mod

    sandbox = tmp_path_factory.mktemp("blob_cache")

    def _fake_root(cfg=None):
        bucket = blobs_mod._safe_seg(getattr(cfg, "bucket", "")) or "_unconfigured"
        return Path(sandbox) / bucket

    monkeypatch.setattr(blobs_mod, "cache_root", _fake_root)
    yield


@pytest.fixture(autouse=True)
def _isolate_convert_log(tmp_path_factory, monkeypatch):
    """`转格式记录.log` 落临时目录，绝不追加到开发机的 `<data_root>/转格式记录.log`。

    2026-09-24 迁仓比对 E 盘与抢救副本时抓到的，是同一类伤害的第四回：`convert_log.log_path()`
    走真实 `data_root()`，于是**每跑一遍全套测试，真数据盘上的回执就多出几十条测试产生的记录**
    ——那份日志本来是拿来数「模型忘了哪几条规矩」的，混进测试数据，数出来的就不是真事。
    要验证真实日志位置的测试自己 monkeypatch `log_path` 回去即可。
    """
    from bll.formats import convert_log

    sandbox = tmp_path_factory.mktemp("convert_log")
    monkeypatch.setattr(convert_log, "log_path", lambda: Path(sandbox) / convert_log.LOG_NAME)
    yield


@pytest.fixture(autouse=True)
def _restore_theme_state():
    """每个用例跑完把主题模式与字号缩放还回原样（2026-09-24 缺省改成浅色时加）。

    `bll.widgets.theme` 的当前模式是进程级全局量：某个用例切到深色没切回来，后面所有
    按「当前主题」取色的断言都在另一套主题里跑——红得莫名其妙，还跟用例顺序有关。
    """
    from bll.widgets import theme

    mode, scale = theme.current_mode(), theme.font_scale()
    yield
    theme.set_mode(mode)
    theme.set_font_scale(scale)


@pytest.fixture(scope="session", autouse=True)
def _close_qt_windows_before_exit():
    """跑完把 Qt 的窗口收干净再让解释器退出。

    2026-09-06 两次抓到：全部用例都跑过了（一个 F 都没有）、打完 100% 之后**进程以 116 崩掉**，
    faulthandler 打的是 C 层栈——这是 PySide6 在解释器关闭时的析构竞争：十几个离屏测试模块各自
    持有 `_app = QApplication.instance() or QApplication([])`，退出时 Python 的 GC 与 Qt 抢着
    析构还活着的顶层窗口。测试结论其实是绿的，但退出码是红的，两次都得人工去翻输出才敢下结论。

    这里在会话最后主动 close + deleteLater 掉所有顶层窗口，并把事件循环走完，让 Qt 自己把它们
    释放干净；之后解释器再关就没有东西可抢了。**只清窗口，不销毁 QApplication**——单例交给
    Qt 自己收，硬删它反而会引发同一类崩溃。
    """
    yield
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    for widget in list(app.topLevelWidgets()):
        try:
            widget.close()
            widget.deleteLater()
        except RuntimeError:
            pass            # 已经被 Qt 释放过了，跳过
    app.processEvents()


@pytest.fixture(autouse=True)
def _never_call_the_real_model(monkeypatch):
    """全套测试零联网：模型一律 mock。

    2026-09-23 查实这一条此前**没有任何一处在守**——CLAUDE.md 写着「测试（零联网：llm mock 模式）」，
    靠的是各用例自己打桩；开发机数据盘上的 llm.yaml 是真配置，一条没打桩的用例
    （核对框读扫描件那条）当场打了两次真模型、等了四分钟。现在把 `chat()` 取缺省配置的那一格
    钉成 mock：真配置照读（模型名、家、上限都在），只是加一面 `mock: true` 的旗，
    `llm_client.chat` 见旗就回演示样例、不打网。用例要真模型的没有——要真跑请写脚本，别进 pytest。
    """
    from bll.ai import llm_client

    real = llm_client.load_llm_config

    def mocked():
        try:
            cfg = dict(real() or {})
        except Exception:  # noqa: BLE001 - 配置读不出也照样 mock
            cfg = {}
        cfg["mock"] = True
        return cfg

    monkeypatch.setattr(llm_client, "load_llm_config", mocked)
