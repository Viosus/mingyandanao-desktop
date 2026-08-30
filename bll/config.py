"""配置读写：真配置 config/*.yaml 优先，缺失时回落 *.example.yaml。

公司惯例：每次调用现读（改完即生效，不缓存）；真配置不进 git。

**写入口径（2026-08-27 加，为设置页的可调项服务）**：
- 只有 `_WRITABLE` 里的允许程序写：`ui`（外观、眼睛位置）与 `paths`（导出目录）。
  **绝不写 `llm.yaml`（含 API Key）与 `auth.yaml`（含 cloud_secret、维护口令哈希）**
  ——那两份只能由人手工编辑，避免密钥经由界面状态、日志或误操作外泄。
- 写入位置**恒定落在 `<data_root>/config/`**，不写仓库目录：打包后 `config/`
  在 `_internal/` 里，装到 Program Files 就是只读的，往那儿写会静默失败，
  用户改了设置却存不下还不知道为什么。
- 读取优先级：`<data_root>/config/x.yaml` → 仓库 `config/x.yaml` → `x.example.yaml`。
- 原子写：先写 `.tmp` 再 `os.replace`，避免写一半断电留下坏文件。
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_DIR = _ROOT / "config"

# 允许程序写入的配置（其余一律只读，见文件头口径）
_WRITABLE = {"ui", "paths"}

_DEFAULT_DATA_ROOT = "D:/明之言ERPF系统_data"


def _data_root() -> Path:
    """数据盘根目录。注意不能调 load_app_config 以免与本函数互相递归。"""
    for name in ("app.yaml", "app.example.yaml"):
        path = _CONFIG_DIR / name
        if path.is_file():
            try:
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                root = str(data.get("data_root") or "").strip()
                if root:
                    return Path(root)
            except (OSError, yaml.YAMLError):
                break
    return Path(_DEFAULT_DATA_ROOT)


def user_config_dir() -> Path:
    """用户可写配置目录（`<data_root>/config`）。"""
    return _data_root() / "config"


def _candidates(stem: str) -> list[Path]:
    """按优先级列出候选文件：用户配置 → 仓库真配置 → 仓库模板。"""
    return [
        user_config_dir() / f"{stem}.yaml",
        _CONFIG_DIR / f"{stem}.yaml",
        _CONFIG_DIR / f"{stem}.example.yaml",
    ]


def _load_yaml(stem: str) -> dict:
    for path in _candidates(stem):
        if path.is_file():
            try:
                with open(path, encoding="utf-8") as f:
                    return yaml.safe_load(f) or {}
            except (OSError, yaml.YAMLError):
                continue          # 坏文件跳过，让后面的兜底
    return {}


def _save_yaml(stem: str, data: dict) -> Path:
    """原子写入用户配置目录。只允许 `_WRITABLE` 里的配置。"""
    if stem not in _WRITABLE:
        raise PermissionError(
            f"配置「{stem}」不允许由程序写入——含密钥的配置只能手工编辑 config/{stem}.yaml"
        )
    target = user_config_dir() / f"{stem}.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    os.replace(tmp, target)
    return target


# ── 只读配置 ──────────────────────────────────────────────────────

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


def load_sources_config() -> dict:
    """客户资料源的扫描口径（目录跳过表、文档分类词表、自动解析白名单）。"""
    return _load_yaml("sources")


def load_pricing_config() -> dict:
    """报价开关与舍入口径。**价目表本身在库里不在这**（见该文件头部口径）。"""
    return _load_yaml("pricing")


def load_paths_config() -> dict:
    """可由界面修改的路径（导出目录、skill 目录）。见 config/paths.example.yaml。"""
    return _load_yaml("paths")


def save_paths_config(data: dict) -> Path:
    return _save_yaml("paths", data)


def update_paths_config(**patch) -> dict:
    """读—改—写。与 `update_ui_config` 同样是**浅合并**，改嵌套键要先读旧值。"""
    data = load_paths_config()
    data.update(patch)
    save_paths_config(data)
    return data


def load_skills_config() -> dict:
    """skill 的类别词表与 md 生成参数。每次现读（铁律 4）。**只读**：
    skills.yaml 是人工维护的词表，程序不写（不在 _WRITABLE 里）。"""
    return _load_yaml("skills")


def load_forms_config() -> dict:
    """会话里可填写表单的字段定义（合同等）。"""
    return _load_yaml("forms")


def load_company_config() -> dict:
    """我方固定信息（抬头、落款、开户）。未填的字段留 TODO(plant)。"""
    return _load_yaml("company")


# ── 界面配置（可写） ───────────────────────────────────────────────

def load_ui_config() -> dict:
    return _load_yaml("ui")


def save_ui_config(data: dict) -> Path:
    """整份覆盖写入界面配置。返回落盘路径。"""
    return _save_yaml("ui", data)


def update_ui_config(**patch) -> dict:
    """读—改—写：只更新给到的键，返回更新后的完整配置。

    嵌套字典做浅合并（如 `update_ui_config(eye={"corner": "br"})` 只改 corner，
    不会把 eye 下的其他键抹掉）。
    """
    data = load_ui_config()
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            merged = dict(data[key])
            merged.update(value)
            data[key] = merged
        else:
            data[key] = value
    save_ui_config(data)
    return data
