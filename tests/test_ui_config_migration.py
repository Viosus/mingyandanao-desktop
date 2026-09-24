"""界面配置的版本与一次性迁移（2026-09-24 明言大脑电脑版：浅色为缺省、照抄得到大脑）。

`load_ui_config()` 读到第一份存在的文件就整份返回、不与模板合并；`update_ui_config()`
第一次写的时候会把整份模板抄进用户的 ui.yaml。所以老机器的 ui.yaml 里那句 `theme: dark`、
那个 `eye.offset: [16, 96]`、那一整份旧引导文案，**都不是人选的**。这里锁：
- 读的一侧（`ui_theme`）不写文件就能把老文件判成浅色（自检、截图走的就是这一条）；
- 迁移只动「抄出来的」那几格，人拖过的眼睛位置、人看过的页面一格不动；
- 迁移之后人在设置页选的深色照选的来（版本号跟着写）；
- 引导文案从模板读，不从用户那份读。
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.config as cfg  # noqa: E402

_OLD_FILE = {
    "theme": "dark",
    "font_scale": 1.0,
    "eye": {"enabled": True, "corner": "br", "offset": [16, 96], "seen": ["dict"],
            "tips": {"format": "手写或拍照的料单在这页转成能用的格式……「读图纠错」页签……"}},
    "window": {"width": 1440, "height": 900},
}


def _write_user_file(data: dict) -> Path:
    path = cfg.user_config_dir() / "ui.yaml"          # conftest 已把它指到沙盒
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def test_template_is_light_and_versioned() -> None:
    template = cfg.load_ui_template()
    assert template.get("theme") == "light"
    assert template.get("ui_version") == cfg.UI_CONFIG_VERSION


def test_old_files_read_as_light_without_writing_anything() -> None:
    path = _write_user_file(_OLD_FILE)
    before = path.read_text(encoding="utf-8")
    assert cfg.ui_theme() == "light", "老文件里的 dark 是模板抄出来的，不是人选的"
    assert path.read_text(encoding="utf-8") == before, "读主题不许写文件（自检与截图也走这一条）"


def test_a_theme_chosen_after_the_upgrade_is_respected() -> None:
    _write_user_file({**_OLD_FILE, "ui_version": cfg.UI_CONFIG_VERSION})
    assert cfg.ui_theme() == "dark"
    _write_user_file({"theme": "no-such-theme", "ui_version": cfg.UI_CONFIG_VERSION})
    assert cfg.ui_theme() == "light"


def test_migration_touches_only_what_was_copied_from_the_old_template() -> None:
    path = _write_user_file(_OLD_FILE)
    assert cfg.migrate_ui_config() is True
    data = _read(path)
    assert data["theme"] == "light"
    assert data["ui_version"] == cfg.UI_CONFIG_VERSION
    assert "offset" not in data["eye"], "老模板那个缺省位置交还给代码缺省"
    assert "tips" not in data["eye"], "抄下来的旧引导文案删掉，文案一律从模板读"
    # 人自己的东西一格不动
    assert data["eye"]["seen"] == ["dict"]
    assert data["eye"]["corner"] == "br"
    assert data["window"] == {"width": 1440, "height": 900}
    assert cfg.migrate_ui_config() is False, "迁过一次就不再迁"


def test_a_dragged_eye_position_survives_the_migration() -> None:
    path = _write_user_file({**_OLD_FILE, "eye": {"enabled": True, "offset": [300, 40]}})
    cfg.migrate_ui_config()
    assert _read(path)["eye"]["offset"] == [300, 40], "人拖过的位置不是模板抄的，不许动"


def test_no_user_file_means_nothing_to_migrate() -> None:
    path = cfg.user_config_dir() / "ui.yaml"
    if path.exists():
        path.unlink()
    assert cfg.migrate_ui_config() is False
    assert not path.exists(), "没有用户文件时读的就是新模板，迁移不该凭空写一份出来"


def test_settings_page_writes_the_version_with_the_theme(monkeypatch) -> None:
    """设置页选了深色：版本号要一起写，否则下次启动 ui_theme() 又把它判回浅色。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.settings_activity import SettingsActivity
    from ui.styles import loader

    monkeypatch.setattr(loader, "reload_app_styles", lambda *a, **k: None)
    _write_user_file(_OLD_FILE)
    page = SettingsActivity()
    assert page._theme_box.currentData() == "light"        # noqa: SLF001 - 老文件读作浅色
    page._theme_box.setCurrentIndex(page._theme_box.findData("dark"))   # noqa: SLF001
    assert cfg.ui_theme() == "dark"


def test_guide_tips_come_from_the_template(monkeypatch) -> None:
    """用户 ui.yaml 里那份是抄下来的旧文案（还在说「格式页」「读图纠错」），不从它读。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    stale = {"eye": {"enabled": True, "seen": [],
                     "tips": {"dict": "旧文案：词典页在更多菜单里", "orders": "旧文案：接单页"}}}
    monkeypatch.setattr(cfg, "load_ui_config", lambda: stale)
    from activity.main_window import MainWindow

    win = MainWindow()
    said: list[str] = []
    monkeypatch.setattr(win._eye, "say", lambda text, **kw: said.append(text))   # noqa: SLF001
    win._maybe_guide("dict")                       # noqa: SLF001
    template_tip = str(cfg.load_ui_template()["eye"]["tips"]["dict"]).strip()
    assert said == [template_tip], "冒出来的该是模板里那条，不是用户文件里抄下来的旧文案"
    said.clear()
    win._maybe_guide("orders")                     # noqa: SLF001 - 模板里没有 orders 的文案
    assert said == [], "用户文件里独有的旧文案不该冒出来"
    win.close()


def test_template_reader_ignores_a_stale_installed_copy(monkeypatch, tmp_path) -> None:
    """装机向导抄出来的 config/ui.yaml 从不更新，模板一律只认 ui.example.yaml。"""
    (tmp_path / "ui.yaml").write_text("eye:\n  tips:\n    dict: 旧的\n", encoding="utf-8")
    (tmp_path / "ui.example.yaml").write_text("eye:\n  tips:\n    dict: 新的\n", encoding="utf-8")
    monkeypatch.setattr(cfg, "_CONFIG_DIR", tmp_path)
    assert cfg.load_ui_template()["eye"]["tips"]["dict"] == "新的"


def test_migration_keeps_a_backup_of_the_old_file() -> None:
    path = _write_user_file(_OLD_FILE)
    original = path.read_bytes()
    assert cfg.migrate_ui_config() is True
    backup = path.with_name("ui.yaml.v1.bak")
    assert backup.is_file() and backup.read_bytes() == original, "改之前要原样留一份"


def test_a_broken_ui_yaml_does_not_break_startup() -> None:
    """手改坏了的 ui.yaml（顶层写成列表）：读主题照样给浅色、迁移不动它，不许抛。"""
    path = cfg.user_config_dir() / "ui.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("- 这不是一份配置\n", encoding="utf-8")
    assert cfg.ui_theme() == "light"
    assert cfg.migrate_ui_config() is False
