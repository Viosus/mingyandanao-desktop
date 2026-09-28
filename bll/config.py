"""配置读写：真配置 config/*.yaml 优先，缺失时回落 *.example.yaml。

公司惯例：每次调用现读（改完即生效）；真配置不进 git。

**「现读」从 2026-09-25 起是按文件的改动时间判，不是每次都重新解析**（切页卡顿那一轮）：
`_load_yaml` 记着每份文件上一次读到的 `(mtime_ns, size, inode)` 与解析结果，三样都没变就交一份
深拷贝、不再开文件——切一次页要读十几遍 ui.yaml / check_rules.yaml，YAML 解析是那一下里最贵的
纯 CPU 活。文件被改了（人手改、`_save_yaml` 原子写、登录下发）三样里至少一样会变，下一次读
就是新内容，「改完即生效」这条不动；`_save_yaml` 写完还会主动把那一份丢掉，不指望时间戳。
**不在的文件不进缓存**（下一次它出现了要读得到），读坏的也不进。
**刚写过 20 毫秒以内的文件不信缓存、重读**（`_just_written`）：那三样键对原子替换与 `_forget_yaml`
这两种写法是精确的，而别的进程**原地改写**成同样大小、又落在同一个改动时间刻度里时三样都不变
——20 毫秒这一小段就是给它留的，过了这一段改动时间必然不同。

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
import time
from copy import deepcopy
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_DIR = _ROOT / "config"

# 允许程序写入的配置（其余一律只读，见文件头口径）
#: dwg.yaml 里只有转换器路径、超时这类不含密钥的键，2026-09-08 起允许设置页写它
#: （「CAD 通道没有打通」：装好的程序没有任何地方能填转换器路径）。
_WRITABLE = {"ui", "paths", "dwg"}

_DEFAULT_DATA_ROOT = "D:/明之言ERPF系统_data"


#: 按文件缓存的解析结果：{路径: (mtime_ns, 大小, inode, 解析出来的 dict)}（见文件头）。
#: inode（Windows 上是文件索引）也进键：`_save_yaml` 是原子替换，换出来的是另一个文件，
#: 就算大小相同、改动时间落在同一个时钟刻度里（Windows 文件时间常常只有十几毫秒的精度），
#: 这一样也变了。
_YAML_CACHE: dict = {}

#: 改动时间离现在不到这么多纳秒（20 毫秒）的文件不信缓存、重读（见 `_just_written`）。
_FRESH_WINDOW_NS = 20_000_000

#: 现在几点（纳秒）。单独放一个名字是给测试钉时钟用的——那条护栏要证明的是「同一个
#: 时钟刻度里的原地改写读得到新内容」，靠真时钟跑不出确定的结果。
_now_ns = time.time_ns


def _just_written(mtime_ns: int) -> bool:
    """这份文件是不是刚被写过（改动时间离现在不到 `_FRESH_WINDOW_NS`）。

    缓存键 `(mtime_ns, size, inode)` 对两种写法是**精确**的：程序自己的 `_save_yaml` 是原子替换
    （inode 变）而且写完主动 `_forget_yaml`；别的进程**原地改写**（登录下发、人在编辑器里存、
    工具脚本）却可能三样都不变——大小相同、又落在同一个改动时间刻度里（文件时间的刻度大约
    1 毫秒，Windows 上还常常更粗），于是拿着旧内容当新的。所以刚写过的那 20 毫秒里一律重读：
    改写只可能撞进这一小段，过了它改动时间必然与缓存里的不同。
    """
    return abs(_now_ns() - int(mtime_ns)) < _FRESH_WINDOW_NS


def _read_yaml_file(path: Path) -> dict:
    """读一份 YAML（走缓存）。文件不在 / 读坏 / 不是字典一律照原来的异常抛给调用方判。

    缓存只在三样都没变**而且**文件不是刚写过的（`_just_written`）时才用。"""
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _YAML_CACHE.get(path)
    if hit is not None and hit[0] == key and not _just_written(st.st_mtime_ns):
        return deepcopy(hit[1])
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    _YAML_CACHE[path] = (key, data)
    return deepcopy(data)


def _forget_yaml(path: Path) -> None:
    """写过 / 删过这一份之后把缓存丢掉（不指望时间戳一定变）。"""
    _YAML_CACHE.pop(path, None)


def clear_config_cache() -> None:
    """把全部缓存丢掉。给工具与测试用；正常运行不需要——改了文件下一次读自然是新的。"""
    _YAML_CACHE.clear()


def _data_root() -> Path:
    """数据盘根目录。注意不能调 load_app_config 以免与本函数互相递归。"""
    for name in ("app.yaml", "app.example.yaml"):
        path = _CONFIG_DIR / name
        if path.is_file():
            try:
                data = _read_yaml_file(path)
                root = str(data.get("data_root") or "").strip()
                if root:
                    return Path(root)
            except (OSError, yaml.YAMLError, AttributeError):
                # AttributeError：顶层不是字典（手改坏了）——与读坏一样按缺省走
                break
    return Path(_DEFAULT_DATA_ROOT)


def data_root() -> Path:
    """数据盘根目录（app.yaml 的 data_root）。**不保证存在**——换机 / 换盘之后
    这一行没跟着改是真发生过的事故（2026-09-11：指着一个不存在的 D 盘路径，
    于是连接配置找不到、程序静默退回单机空库）。要判在不在用 `.is_dir()`，
    诊断口径见 `bll/store/db.connection_status`。"""
    return _data_root()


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


def config_search_paths(stem: str) -> list[Path]:
    """某份配置的查找顺序（诊断用：告诉用户「我按这个顺序找过，都没有」）。"""
    return _candidates(stem)


def _load_yaml(stem: str) -> dict:
    """按候选顺序读第一份读得出的。走 `_read_yaml_file` 的缓存（文件没变就不再开文件）。"""
    for path in _candidates(stem):
        if path.is_file():
            try:
                return _read_yaml_file(path)
            except (OSError, yaml.YAMLError):
                _forget_yaml(path)
                continue          # 坏文件跳过，让后面的兜底
    return {}


def _save_yaml(stem: str, data: dict) -> Path:
    """原子写入用户配置目录。只允许 `_WRITABLE` 里的配置。写完把这一份的缓存丢掉。"""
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
    _forget_yaml(target)
    return target


# ── 提示词（md）的读写 ────────────────────────────────────────────
#
# 提示词不是 YAML，走单独一条路；口径与 `_save_yaml` 一样：
# 读 = 用户配置目录 → 仓库 config；写 = **恒定落 `<data_root>/config/`**
# （打包后仓库 config 在 `_internal/` 里，装到 Program Files 就是只读的，
#  往那儿写会静默失败，人改了却存不下还不知道为什么）。

#: 允许程序写的提示词。**只有格式规矩这一份**——`prompt_chat.md` 与
#: `prompt_check_ai.md` 里写着铁律（「涉及库里数据必须先调工具」「你一个数都不算」），
#: 界面上给改就等于给了一个「把护栏拆掉」的按钮，而拆掉之后不会有任何一处报警。
_WRITABLE_PROMPTS = {"prompt_doc_format.md"}


def prompt_search_paths(name: str) -> list[Path]:
    """某份提示词的查找顺序（诊断用，也是界面上要如实写出来的那两行）。"""
    return [user_config_dir() / name, _CONFIG_DIR / name]


def load_prompt_text(name: str) -> tuple[str, Path | None]:
    """现在真正生效的那一份。返回 (正文, 它在哪儿)；一份都没有时返回 ("", None)。"""
    for path in prompt_search_paths(name):
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8"), path
        except OSError:
            continue
    return "", None


def builtin_prompt_text(name: str) -> str:
    """随程序发出去的那一份（「恢复出厂」用）。没有就返回空串。"""
    path = _CONFIG_DIR / name
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError:
        return ""


def save_prompt_text(name: str, text: str) -> Path:
    """原子写入用户配置目录。只允许 `_WRITABLE_PROMPTS` 里的那几份。"""
    if name not in _WRITABLE_PROMPTS:
        raise PermissionError(
            f"提示词「{name}」不允许由界面改——它里面写着铁律，只能手工编辑 config/{name}"
        )
    target = user_config_dir() / name
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, target)
    return target


def reset_prompt_text(name: str) -> Path | None:
    """把用户配置目录那一份删掉 = 回到随程序发出去的那一份。返回删掉的那条路径。"""
    if name not in _WRITABLE_PROMPTS:
        raise PermissionError(f"提示词「{name}」不允许由界面改")
    target = user_config_dir() / name
    if not target.is_file():
        return None
    target.unlink()
    return target


# ── 只读配置 ──────────────────────────────────────────────────────

def load_app_config() -> dict:
    return _load_yaml("app")


def _db_yaml_is_real(cfg: dict) -> bool:
    """db.yaml 是不是真配置（主机与口令都不是占位）。模板 db.example.yaml 全是 TODO。"""
    host = str(cfg.get("host") or "").strip()
    password = str(cfg.get("password") or "")
    return bool(host) and not host.startswith("TODO") and bool(password) and not password.startswith("TODO")


def load_db_config() -> dict:
    """数据库引擎与连接参数（2026-09-05 共库）。

    引擎来自 app.yaml 的 `database.engine`：
    - `auto`（缺省）：取回过真的 db.yaml 就是 mysql，否则 sqlite；
    - `sqlite` / `mysql`：强制。mysql 但没配置时由 db.connect 报中文错，**不静默回落**。
    连接参数来自 db.yaml——登录公司账号后由 bll/auth/db_provision.py 落到
    `<data_root>/config/db.yaml`（查找顺序同其它配置：用户目录 → 仓库真配置 → db.example.yaml 的占位）。
    db.yaml 含口令，**不在 `_WRITABLE` 里**，与 llm.yaml 同一口径。
    """
    app = load_app_config()
    section = app.get("database")
    engine = (str((section or {}).get("engine") or "auto").strip().lower()
              if isinstance(section, dict) else "auto")
    db_cfg = _load_yaml("db") or {}
    if engine == "auto":
        engine = "mysql" if _db_yaml_is_real(db_cfg) else "sqlite"
    cfg: dict = {"engine": engine}
    if engine == "mysql":
        cfg.update(db_cfg)
        cfg["engine"] = "mysql"
    return cfg


def load_llm_config() -> dict:
    return _load_yaml("llm")


def load_ai_routing_config() -> dict:
    """对话的模型分流口径：长难问题走强模型、简单问题走快模型（2026-09-11 拍板）。

    **单独一份文件、不并进 llm.yaml**：llm.yaml 由公司服务器整份下发覆盖
    （bll/auth/llm_provision.py），词表放进去会被下一次登录冲掉。这份没有密钥，
    服务器不碰；厂里要改就在 `<data_root>/config/ai_routing.yaml` 覆盖。
    只换模型名不换服务商——base_url / api_key 恒取 llm.yaml 的 text 段。
    """
    return _load_yaml("ai_routing")


def load_oss_config() -> dict:
    """阿里云 OSS 对象存储配置（2026-09-06 所有业务文件上云）。

    桶 / endpoint / 密钥来自 oss.yaml——过渡期可本机手工填，日后由 bll/auth/oss_provision.py
    登录下发到 `<data_root>/config/oss.yaml`（查找顺序同其它配置）。含密钥，**不在 `_WRITABLE` 里**，
    与 llm.yaml / db.yaml 同一口径。没配好时返回的占位配置会被 bll/store/oss 判成「未启用」，
    文件仍只存本机 archive，不静默失败。
    """
    return _load_yaml("oss")


def load_dwg_config() -> dict:
    return _load_yaml("dwg")


def load_brain_config() -> dict:
    """明言大脑（手机版服务器）接口配置（brain.yaml，2026-09-25 改版 P8a）。

    「客户」「会话记录」两页的数据在手机版服务器上，这份只有地址、超时、分页与界面枚举，
    **没有密钥**（会话令牌在凭证文件里）。服务器下发的只有 auth/db/oss/llm 四份，这份不会被覆盖。
    **不在 `_WRITABLE` 里**：地址改了等于换一台主机收凭证，只许人手工改（主机另有代码级白名单把关）。
    取用一律走 `bll.brain.settings.load_settings()`——那里校验类型、坏值退回代码缺省。
    """
    return _load_yaml("brain")


def load_formats_config() -> dict:
    """格式页「任意文件 → 文字 / Excel」那条 qwen 主线的上限（formats.yaml，2026-09-16）。"""
    return _load_yaml("formats")


def load_inbox_config() -> dict:
    """AI 收件箱的清单与开关（inbox.yaml，2026-09-28）。只读；模板垫底、逐键合并的口径在
    `bll/inbox/config.py`。"""
    return _load_yaml("inbox")


def load_plant_config() -> dict:
    """工厂加工能力（plant.yaml，2026-09-28，来源：玻璃深加工厂标准加工工艺）。只读；
    设备参数大多还是 TODO(plant)，合并口径在 `bll/inbox/config.py`。"""
    return _load_yaml("plant")


def load_template_yaml(stem: str) -> dict:
    """随程序发出去的那份模板（`config/<stem>.example.yaml`）。读不出返回 {}。

    给「模板垫底、数据盘那份逐键盖上去」的读法用：装机那天铺到数据盘的配置之后覆盖安装
    原样保留，新版模板里新增的段在那份里一行都没有——拿模板垫底，新增的段才读得到。"""
    path = _CONFIG_DIR / f"{stem}.example.yaml"
    try:
        return _read_yaml_file(path) if path.is_file() else {}
    except (OSError, yaml.YAMLError):
        return {}


def load_knowledge_config() -> dict:
    """公司知识层（prompt wiki）的上限（knowledge.yaml，2026-09-26）。只读；代码层缺省在
    `bll/knowledge/config.py`，读到什么逐项覆盖什么。"""
    return _load_yaml("knowledge")


def update_dwg_config(**patch) -> dict:
    """读—改—写 dwg.yaml（落 `<data_root>/config/dwg.yaml`）。浅合并，同 update_paths_config。

    设置页「CAD 通道」用：填转换器路径、切通道。没有密钥，所以允许程序写。
    """
    data = load_dwg_config()
    data.update(patch)
    _save_yaml("dwg", data)
    return data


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


def load_cost_model_config() -> dict:
    """全自动算价的价表**种子**（config/cost_model.yaml，含本厂成本价，不进 git）。

    只在「导入成本模型价表」时读一次；真正生效的价表在云库 price_rules 的「成本模型」价目表里
    （2026-09-08，见 config/cost_model.example.yaml 头部）。公式系数在 load_pricing_config 的 cost_model 段。
    """
    return _load_yaml("cost_model")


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


# ── 界面配置的版本与一次性迁移（2026-09-24 改版：明言大脑电脑版照抄得到大脑） ──────────
#
# 为什么要迁移，而不是改模板就完了：`load_ui_config()` 读到**第一份存在的文件就整份返回**，
# 不与模板合并；而 `update_ui_config()` 第一次写的时候会把**整份模板**抄进用户的 ui.yaml
# （拖一下眼睛、点一次「别再提示」都算）。于是几乎每台老机器的 ui.yaml 里都写着
# `theme: dark`、`eye.offset: [16, 96]` 和一整份当时的引导文案——**都不是人选的**，
# 是模板被抄了一遍。只改模板，这些机器一辈子看不到新界面。

#: 界面配置的版本。2 = 明言大脑电脑版（浅色为缺省、得到式外壳）
UI_CONFIG_VERSION = 2

#: 老模板里眼睛的缺省偏移。等于它就说明「没人拖过」，迁移时交还给代码缺省。
#: 2026-09-25（P7）起代码缺省是 [0, 200]、量的是屏幕可用区（眼睛浮到桌面上了，
#: `ui/widgets/eye_assistant.EYE_DEFAULTS`）——交还之后没人拖过的眼睛正好落成贴右边的那枚边签，
#: 这一步因此不用改。人拖过的位置不动：老数字照样是合法的距离，只是改按屏幕量、钳进可用区（D9）。
_OLD_EYE_OFFSET = [16, 96]


def _ui_version(cfg) -> int:
    if not isinstance(cfg, dict):
        return 1
    try:
        return int(cfg.get("ui_version") or 1)
    except (TypeError, ValueError, OverflowError):     # yaml 的 .inf 读出来是无穷大
        return 1


def ui_theme(cfg: dict | None = None) -> str:
    """当前该用哪套主题（light / dark）。

    老文件（没有 `ui_version: 2`）里的 `theme` 是模板抄出来的、不是人选的，一律按浅色；
    新版写过的文件照它写的来（人在设置页选了深色就是深色）。**只读，不写文件**——
    自检与截图也走这一条，验证动作不许改用户配置。
    """
    if cfg is None:
        cfg = load_ui_config() or {}
    if not isinstance(cfg, dict):
        return "light"          # 手改坏了的 ui.yaml（写成了列表 / 一句话）不许把启动拖垮
    if _ui_version(cfg) < UI_CONFIG_VERSION:
        return "light"
    theme = str(cfg.get("theme") or "light")
    return theme if theme in ("light", "dark") else "light"


def load_ui_template() -> dict:
    """界面配置的**模板**：只读 `config/ui.example.yaml`，跳过用户那份、也跳过仓库 ui.yaml。

    它回答的是「随这一版程序发出去的模板长什么样」——测试拿它和代码层缺省（`EYE_DEFAULTS`、
    `PANEL_DEFAULT`、`HOME_DEFAULT`、`GRID_DEFAULT`…）逐格比着钉住，两处不许分叉。
    运行时**不从这里读任何文案**：原先的引导气泡文案（`eye.tips`）2026-09-25 随「眼睛不说话」一起删了，
    模板里也没有那一段了。
    **不读 `config/ui.yaml`**（2026-09-24 对抗式复核逮到）：`tools/first_run_setup.py` 装机时把
    每份模板抄成 `_internal/config/*.yaml` 且从不覆盖，那份就是一辈子不更新的旧模板——
    读它拿到的不是这一版的模板。安装包每次升级都会换新的只有 example 这一份。
    """
    path = _CONFIG_DIR / "ui.example.yaml"
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def is_legacy_eye_offset(cfg: dict, offset) -> bool:
    """这一格眼睛偏移是不是「老模板抄来、没人动过的」那个 [16, 96]（配置版本也还是老的）。

    P7 复核（2026-09-25）：迁移只在数据盘上**有** ui.yaml 时才跑；没有的机器读的是装机那天冻在
    安装目录里的老模板，[16, 96] 当年是按主窗口量的，现在会被当成按屏幕量——眼睛摆在一个谁都没选过的
    位置上，等哪天别的设置一写盘、下次启动迁移一跑，它又跳到新缺省去。读眼睛位置时与迁移用同一条判据。
    """
    try:
        return (_ui_version(cfg if isinstance(cfg, dict) else {}) < UI_CONFIG_VERSION
                and list(offset or []) == _OLD_EYE_OFFSET)
    except TypeError:
        return False


def migrate_ui_config() -> bool:
    """老机器的 ui.yaml 升到 `UI_CONFIG_VERSION`。改了返回 True；不用改 / 改不了返回 False。

    只在**真正启动**那条路上调（`main.py`），自检、截图、测试都不调——验证动作不许改用户配置。
    做三件事，都只动「模板抄出来的、没人选过的」那几格：
    1. `theme` → light（人后来想要深色，到设置页再选一次，选了就会写上新版本号）；
    2. `eye.offset` 还是老模板那个 [16, 96] 的就删掉，交还给代码里的缺省位置；
    3. 删掉 `eye.tips`——那是老版抄进去的引导文案；2026-09-25 起眼睛不再说话，
       模板里也没有这一段了，老文件里的照旧删（留着只是一段没人读的旧文案）。
    写不下去（盘只读、没权限）就算了，不拦启动。
    """
    path = user_config_dir() / "ui.yaml"
    if not path.is_file():
        return False                  # 没有用户文件 = 读的就是新模板，不用迁
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return False
    if not isinstance(data, dict) or _ui_version(data) >= UI_CONFIG_VERSION:
        return False
    data["theme"] = "light"
    eye = data.get("eye")
    if isinstance(eye, dict):
        eye = dict(eye)
        if is_legacy_eye_offset(data, eye.get("offset")):
            eye.pop("offset", None)
        eye.pop("tips", None)
        data["eye"] = eye
    data["ui_version"] = UI_CONFIG_VERSION
    # 先留一份原样备份再改（同 db.yaml 下发时的 `.bak` 惯例）：tips 在注释里一直写着「现场可改」，
    # 手改过的文案、人当初真选过的深色，删掉之后要能找回来
    try:
        backup = path.with_name(path.name + ".v1.bak")
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
    except OSError:
        return False                  # 连备份都留不下就别改——宁可按老样子起
    try:
        save_ui_config(data)
    except OSError:
        return False
    return True
