"""全局测试护栏：**任何测试都不许写到真实数据盘**。

2026-08-28 踩到的：眼睛助手的拖动测试没打桩，松手时 `_save_position()` 真把
`corner=tr` 写进了开发机的 `<data_root>/config/ui.yaml`。测试改掉开发者自己的
配置是很隐蔽的伤害——下次启动应用发现眼睛跑到别的角上，谁也想不到是跑测试跑的。

所以在这里统一把「程序可写的配置目录」重定向到临时目录。需要验证真实写入行为的
测试自己 monkeypatch 回去即可（`bll.config._save_yaml` 的原子写逻辑仍受
`test_config_write` 覆盖，那套测试本来就用的临时路径）。

**只挡写、不挡读**：读配置仍走正常路径（读的是 `*.example.yaml` 兜底），
否则一堆测试拿不到缺省值。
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
