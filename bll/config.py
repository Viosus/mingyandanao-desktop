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
- 只有 `_WRITABLE` 里的允许程序写：`ui`（外观、眼睛位置）与 `dwg`（CAD 转换器路径）。
  （原先还有 `paths`（导出目录）：2026-09-15 起导出目录固定 `<data_root>/exports`，那两个写函数
  再没人调，2026-10-04 连同白名单里的 `paths` 一起删；`paths.yaml` 现在只装发版脚本读的 `web_release`。）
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
_WRITABLE = {"ui", "dwg"}

_DEFAULT_DATA_ROOT = "D:/明之言ERPF系统_data"


def _has_any_data(path: Path) -> bool:
    """这个数据盘根里已经有东西了（老装机没跑配置向导、数据一直落在老缺省盘符里）。
    2026-11-21 用户报新电脑登录「存不进 D:/明之言ERPF系统_data」**广泛存在、推测和电脑安全相关**：
    新机器没有 D 盘、D 盘是只读介质（光驱 / 恢复分区）、杀毒软件挡着写盘符根，都会让这个老缺省写不进。
    所以只在老盘符里**已经有数据**时才沿用，别的机器一律用本机缺省。"""
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError:
        return False


def _local_default_root() -> Path:
    """这台电脑自己的兜底数据盘根（装机没配过时）：%LOCALAPPDATA% 下，普通账号就能写、
    不用管理员、安全软件不拦。配置向导（first_run_setup）与设置页「更换存储位置」照旧可以再换。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("USERPROFILE") or str(Path.home())
    return Path(base) / "明言大脑电脑版_data"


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

#: 解析 YAML 用 libyaml 那一版（2026-10-04 卡顿排查实测：26 份配置逐份结果相同，快约 8 倍——
#: 建界面那一下 8 次解析 12.9 → 1.6 毫秒）。两套 venv 与打出来的包都带着 `_yaml` 那个扩展；
#: 万一哪个构建里没有（`yaml.cyaml` 导不进来时 PyYAML 不定义这个名字），退回纯 Python 的 SafeLoader，
#: 认的标签一样（都是 YAML 1.1 的安全子集），抛的异常也是同一族 `yaml.YAMLError`。
#: **「结果相同」只对随包那几份模板成立**（同日复核实测，PyYAML 6.0.3）：人手改的文件里两边有出入——
#: 冒号后 / 行尾 / 注释前 / 流式列表里夹着 Tab，纯 Python 那一版抛 ScannerError（整份当坏文件跳过、
#: 数据盘的 auth.yaml 判 BROKEN_KEY），libyaml 照常读出来（auth.yaml 仍要过 `enabled` 必须是布尔那道闸）；
#: 反过来，**文件中间**某一行开头夹着 BOM（两份文件拼接出来的），纯 Python 那一版把它读进键名，
#: libyaml 抛 ParserError、整份跳过。文件开头的 BOM（Win7 记事本另存的 UTF-8）两边一样。
#: 前者是放宽（原先读不出的现在读得出、内容照样过各自的校验），后者罕见且是跳过不是读错，所以不为它退回慢的那一版。
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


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
        data = yaml.load(f, Loader=_YAML_LOADER) or {}
    _YAML_CACHE[path] = (key, data)
    return deepcopy(data)


def _forget_yaml(path: Path) -> None:
    """写过 / 删过这一份之后把缓存丢掉（不指望时间戳一定变）。"""
    _YAML_CACHE.pop(path, None)


def _data_root() -> Path:
    """数据盘根目录。注意不能调 load_app_config 以免与本函数互相递归。

    **先看设置页「更换存储位置」记下的那一个**（2026-11-19，`bll/data_location`：`%ProgramData%` 下一份小文件，
    一个进程只读一次），没选过才照旧看装机目录里那份 app.yaml 的 `data_root`。

    装机配过的 app.yaml 写了什么就照用什么（不存在也照用、照实报，不静默换——2026-09-11 口径）。
    一份都没配过（只有随包的模板 / 连模板都没有）：老缺省 `D:/明之言ERPF系统_data` **只在里面已经有
    数据时沿用**（老装机没用向导），别的机器一律换本机缺省（`_local_default_root`）——不碰盘符根，
    没有 D 盘 / 只读介质 / 杀毒软件挡着写都影响不到（2026-11-21 用户报新电脑登录错误「广泛存在」的修法）。"""
    from bll import data_location

    chosen = data_location.chosen_root()
    if chosen is not None:
        return chosen
    app = _CONFIG_DIR / "app.yaml"
    if app.is_file():
        try:
            data = _read_yaml_file(app)
            root = str(data.get("data_root") or "").strip()
            if root:
                return Path(root)
        except (OSError, yaml.YAMLError, AttributeError):
            # AttributeError：顶层不是字典（手改坏了）——与读坏一样按缺省走
            default = Path(_DEFAULT_DATA_ROOT)
            return default if _has_any_data(default) else _local_default_root()
    example = _CONFIG_DIR / "app.example.yaml"
    if example.is_file():
        try:
            data = _read_yaml_file(example)
            root = str(data.get("data_root") or "").strip()
            if root:
                got = Path(root)
                return got if _has_any_data(got) else _local_default_root()
        except (OSError, yaml.YAMLError, AttributeError):
            pass
    default = Path(_DEFAULT_DATA_ROOT)
    return default if _has_any_data(default) else _local_default_root()


def data_root() -> Path:
    """数据盘根目录（app.yaml 的 data_root）。**不保证存在**——换机 / 换盘之后
    这一行没跟着改是真发生过的事故（2026-09-11：指着一个不存在的 D 盘路径，
    于是连接配置找不到、程序静默退回单机空库）。要判在不在用 `.is_dir()`，
    诊断口径见 `bll/store/db.connection_status`。"""
    return _data_root()


def data_path(*parts: str) -> Path:
    """`<data_root>/<parts…>`——数据盘上的一个位置（2026-10-04 「data_root 只认一处」）。

    **凡是落在数据盘上的路径都从这里或 `data_root()` 出**，不许再写
    `load_app_config().get("data_root") or "D:/…"`：那是第二份判据——它先看
    `<data_root>/config/app.yaml`，人手放一份进去就能把库、图纸缓存、归档目录悄悄挪到别处，
    而设置页与 `connection_status` 说的还是这里这一份；隔离（自检 / 截图 / pytest / 探针）也就
    得逐个模块去换，漏一个就是验证动作写进生产数据盘（留档里记着四回）。
    走 `data_root()`（按模块属性现查）而不是 `_data_root()`：换哪一个都换得到这里。
    **不建目录**——要建由调用方建，判在不在的口径见 `data_root`。"""
    return data_root().joinpath(*parts)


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
# 提示词不是 YAML，走单独一条路：读 = 用户配置目录 → 仓库 config。
# **程序不写任何一份提示词**（2026-09-30 起）：原先唯一能写的是格式规矩 `prompt_doc_format.md`
# （规则窗改的那份「个人转换规则」），它并进了 AI 规则库（公司知识表里「类型 = 规矩」的页），
# 规则窗随之撤掉。剩下的 `prompt_chat.md` / `prompt_check_ai.md` / `prompt_inbox.md` 里写着铁律，
# 只能手工编辑。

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


def load_model_limits_config() -> dict:
    """模型服务一次能收多少与本程序的预算（2026-10-22 调查，`bll/model_limits.py` 按格并上代码缺省与随包模板）。"""
    return _load_yaml("model_limits")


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
    设备参数大多还是 TODO(plant)，合并口径在 `bll/inbox/config.py`。
    写着别家公司标识的那份不用（`_for_this_company`，2026-11-15）。"""
    return _for_this_company(_load_yaml("plant"))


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


def load_shop_config() -> dict:
    """车间草稿本的同步间隔、页图清晰度、勾与手写的上限、图层颜色（shop.yaml，2026-12-02）。只读；
    代码层缺省与夹值在 `bll/shop/config.py`，读到什么逐项覆盖什么。"""
    return _load_yaml("shop")


def load_knowledge_guide_config() -> dict:
    """知识库引导的资料类目清单（knowledge_guide.yaml，2026-11-22）。只读；数据盘上没有这一份时读到的就是随程序发的模板。
    「模板垫底、数据盘那一份按 key 盖上去」的读法在 `bll/knowledge/guide.catalog`。"""
    return _load_yaml("knowledge_guide")


def update_dwg_config(**patch) -> dict:
    """读—改—写 dwg.yaml（落 `<data_root>/config/dwg.yaml`）。浅合并，同 update_ui_config 的顶层键。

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
    """报价的舍入口径与成本模型系数。**价目表本身在库里不在这**（见该文件头部口径）。"""
    return _load_yaml("pricing")


def load_cost_model_config() -> dict:
    """全自动算价的价表**种子**（config/cost_model.yaml，含本厂成本价，不进 git）。

    只在「导入成本模型价表」时读一次；真正生效的价表在云库 price_rules 的「成本模型」价目表里
    （2026-09-08，见 config/cost_model.example.yaml 头部）。公式系数在 load_pricing_config 的 cost_model 段。
    """
    return _load_yaml("cost_model")


def load_paths_config() -> dict:
    """发版脚本的上传目标（`web_release`，`tools/publish_release.py` / `publish_resume.py` 读）。
    见 config/paths.example.yaml。**只读**：2026-10-04 起不在 `_WRITABLE` 里，程序不写这一份。"""
    return _load_yaml("paths")


def load_forms_config() -> dict:
    """会话里可填写表单的字段定义（合同等）。"""
    return _load_yaml("forms")


def load_company_config() -> dict:
    """我方固定信息（抬头、落款、开户）。未填的字段留 TODO(plant)。
    写着别家公司标识的那份不用（`_for_this_company`，2026-11-15）。"""
    return _for_this_company(_load_yaml("company"))


# ── 按公司下发的几份：只给那一家用（2026-11-15） ─────────────────────
#
# 用户：「同一台电脑先后登录不同公司不能通用本厂资料」「后续会有别的公司加入明言大脑」。
# 本厂资料（company.yaml）与工厂能力（plant.yaml）登录时按公司下发，原先只在下载那一刻核对公司：
# 同一台电脑先登锦绣前程、再登明之言，明之言服务器上没放这一份时，数据盘上留着的锦绣前程那份照样用，
# 明之言转出的合同上印着锦绣前程的厂名、地址和收款账号。现在读的时候也核：这份写了 `server_id`、
# 而这台电脑现在配的是另一家公司（数据盘上那份 auth.yaml 的 `server_id`，登录时最先换掉的就是它），
# 就当没有。没写公司标识的（单机手填的那份）、没启用账号系统的单机照旧用。

def logged_in_company() -> str:
    """这台电脑现在配的是哪家公司：下发到数据盘的 auth.yaml 里的 `server_id`。单机、没启用账号系统是空串。"""
    try:
        from bll.auth import service

        cfg = service.load_auth_config()
    except Exception:  # noqa: BLE001 - 读不出账号配置就认不出是哪家，不拦
        return ""
    if not cfg.get("enabled"):
        return ""
    return str(cfg.get("server_id") or "").strip()


def foreign_company(data: dict) -> str:
    """这份按公司下发的配置是不是别家的：是就交回它写的公司标识，不是（或认不出）就是空串。"""
    want = str((data or {}).get("server_id") or "").strip() if isinstance(data, dict) else ""
    if not want:
        return ""
    got = logged_in_company()
    return want if got and got != want else ""


def _for_this_company(data: dict) -> dict:
    return {} if foreign_company(data) else data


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
