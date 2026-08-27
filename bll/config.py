"""配置读取：真配置 config/*.yaml 优先，缺失时回落 *.example.yaml。

公司惯例：每次调用现读（改完即生效，不缓存）；真配置不进 git。
"""

from __future__ import annotations

from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_DIR = _ROOT / "config"


def _load_yaml(stem: str) -> dict:
    for name in (f"{stem}.yaml", f"{stem}.example.yaml"):
        path = _CONFIG_DIR / name
        if path.is_file():
            with open(path, encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
    return {}


def load_app_config() -> dict:
    return _load_yaml("app")


def load_llm_config() -> dict:
    return _load_yaml("llm")


def load_dwg_config() -> dict:
    return _load_yaml("dwg")


def load_check_rules() -> dict:
    return _load_yaml("check_rules")


def load_remark_slots() -> dict:
    return _load_yaml("remark_slots")
