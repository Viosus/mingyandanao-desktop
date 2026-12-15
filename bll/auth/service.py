"""账号与权限：上层唯一入口（判定当前身份、登录/登出、价格字段可见性）。

定位
----
ERPF 缺省是运营部**自己电脑上的单机应用**，不是多人服务端。所以本模块的第一口径是
「不挡路」：没配账号就是全功能可用；只有现场明确要分权（多人共用一台机、或要限制
车间账号看价）时才把 `config/auth.yaml` 的 `enabled` 打开。

权限判定口径（`current_identity`，2026-08-27 拍板，改动须同步改本段）
--------------------------------------------------------------------
1. `enabled: false`（**缺省**）⇒ 单机模式：Identity(username="本机",
   membership="admin", via="standalone")，全功能可用、价格可见。
   理由：强制登录对运营部是纯负担；价格本来就是运营部日常要看的字段。
2. `enabled: true` ⇒ 读本地凭证文件 `<data_root>/auth/credential.json`：
   - 其中 token 是 gls1 且用 `cloud_secret` **离线验签通过**且未过期
     ⇒ Identity(via="cloud")，等级取令牌里的 m（不取凭证文件里自述的 membership，
       文件是用户可改的，令牌才是签过名的真值）；
   - 验签不过 / 已过期 / 超出 `cache_ttl_s` 离线沿用时长 / 没有凭证文件
     ⇒ Identity(username="", membership="basic", via="cache")，`.authenticated`
       为 False，等同未登录，不放行任何等级（连 basic 都不放）。
3. 等级之上还有四层，都取自签过名的令牌、各自只在一处判（2026-11-02 起）：能力 `c`（`caps.py`，多给的）、
   限制 `l`（`limits.py`，少看的）、文件夹范围 `p`（`limits.py`）、岗位 `r` / `f`（`features.py`：这个岗位能用哪些功能，
   用不了的界面上根本不摆）。没有那一格 = 老令牌 / 没设过，行为与改之前逐字相同。

价格口径（`can_see_price`，容易混，务必分清两件事）
----------------------------------------------------
本函数只管**账号权限**这一维：单机模式 True；启用鉴权时需 pro 及以上。
而「提料单/分单等**下车间视图**无论谁看都不显示单价与金额」是**视图属性**，
由调用方（activity/ 的对应页面）自己写死，不查本函数、也不受账号等级影响。
两者是 AND 关系：某个字段最终显示 = 视图允许 且 账号允许。别把视图规则塞进这里。

令牌格式与公司统一账号服务（`D:\\GlassApp\\server\\accounts.py`，云端 8630）
逐字节兼容，实现见同目录 tokens.py。

踩坑
----
- httpx 一律传 `trust_env=False`：Windows 上系统代理（含某些安全软件装的静默代理）
  会劫持 8630 的请求，导致鉴权整条断掉且报错含混。公司在 GlassApp 上踩过，
  此处从第一版就带上，别删。
- 凭证文件用 os.chmod(0o600) 只是**尽力而为**：Windows 上 chmod 只切换只读位，
  并不做 ACL 限制。真要严格隔离得上 icacls；当前部署形态是"个人电脑单用户"，
  按公司惯例接受这个限度，此处留档以免日后误以为已经加固。
- 配置读取自带一个小 loader（`_load_yaml`）：只看安装目录、真配置优先、缺失回落 *.example.yaml。
  2026-10-04 起解析借 `bll/config._read_yaml_file`（按改动时间缓存，改完即生效不变；
  延迟 import），凭据位置的缺省数据盘借 `bll/config.data_root()`——不再自带一份盘符。
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from bll.auth.tokens import membership_label, peek_gls1_expires, rank_at_least, verify_gls1
from bll.context import current as _request_context

_LOG = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_DIR = _ROOT / "config"

# 单机模式的展示名与等级（见文件头口径 1）
STANDALONE_USERNAME = "本机"
STANDALONE_MEMBERSHIP = "admin"

# 价格字段所需的最低等级（启用鉴权时）
PRICE_LEVEL = "pro"

_LOGIN_PATH = "/api/auth/login"
_LOGOUT_PATH = "/api/auth/logout"
_DEFAULT_TIMEOUT_S = 10.0


class AuthError(Exception):
    """登录/鉴权失败。message 已是中文人话，可直接进 UI；细节只进日志。"""


# ---------- 配置（每次现读，改完即生效；真配置优先、回落模板） ----------

def _load_yaml(stem: str) -> dict:
    """安装目录那份：<stem>.yaml 优先，缺失回落 <stem>.example.yaml。**只看安装目录**（`_CONFIG_DIR`），
    不看数据盘——`maintenance` / `credential_path` / `data_root` 只认这一份（见 `_LOCAL_ONLY_KEYS`）。

    解析走 `bll.config._read_yaml_file`（2026-10-04 卡顿排查）：原先这里每次 `current_identity()`
    都重新解析一遍，而那一步还跑在每一次连公司库里。那个函数按 `(mtime_ns, 大小, inode)` 缓存、
    刚写过 20 毫秒内一律重读，改完即生效不变；读坏了照样抛，调用方的判据不变。"""
    from bll.config import _read_yaml_file

    for name in (f"{stem}.yaml", f"{stem}.example.yaml"):
        path = _CONFIG_DIR / name
        if path.is_file():
            return _read_yaml_file(path)
    return {}


#: 只认安装目录那一份的段（**绝不接受下发覆盖**）。
#: `data_root` 也在：`credential_path()` 会拿它决定凭证落在哪——不挡的话，服务器下发一个
#: `data_root` 就等于绕过 `credential_path` 那道禁令（复核 2026-09-13 审出）。
_LOCAL_ONLY_KEYS = ("maintenance", "credential_path", "data_root")

#: 数据盘那份账号配置**存在但读不出**时打在配置上的记号（值 = 中文原因）。
#: 带这个记号的配置一律按「已启用鉴权、当前未登录」处理，见 current_identity。
BROKEN_KEY = "_broken"


def _broken(base: dict, why: str) -> dict:
    out = dict(base)
    out["enabled"] = True           # 这台机器被下发过 = 本该必须登录；判据坏了不等于可以免登录
    out[BROKEN_KEY] = why
    return out


def load_auth_config() -> dict:
    """读账号配置（读法见 `_load_auth_config_as_written`），`base_url` 照 `auth_provision.secure_url` 换成 https。

    2026-11-09 安全评估第二期：老电脑数据盘上那份是服务器当初下发的 `http://…`，口令与 30 天的令牌一直明文上路。
    换在读的这一处，登录、换令牌、取私有配置、权限管理、自动更新都跟着走加密连接，不用等服务器那份一台台重新下发。
    """
    cfg = _load_auth_config_as_written()
    base = cfg.get("base_url")
    if isinstance(base, str) and base:
        from bll.auth.auth_provision import secure_url

        cfg["base_url"] = secure_url(base)
    return cfg


def _load_auth_config_as_written() -> dict:
    """读账号配置：**安装目录那份为底，下发到数据盘的那份浅覆盖在上面**（2026-09-12）。

    为什么要下发（鸡生蛋）：`enabled` 与 `cloud_secret` 原先只能手工填进安装目录，
    于是「启用鉴权」这件事必须一台台机器去改文件——而这两样恰恰要跟着公司走
    （每家客户公司一把 `cloud_secret`）。改成走下发之后，上线动作 = 管理员在服务器上
    放一份 `auth.yaml`，每台机器第一次登录就启用了，客户端不必重新发版。

    **`maintenance` 与 `credential_path` 只取安装目录那份**：前者是维护口令哈希
    （下发能覆盖它 = 服务器能替换本机的维护口令），后者决定凭证落在哪（下发能改它 =
    服务器能指挥客户端往任意路径写文件）。两条都是「服务器不该有的权」。

    **「文件不存在」与「文件存在但读不出」是两回事（2026-09-13 erpf-49 审出，high）**：
    安装目录那份只是模板（`enabled: false`、密钥占位），`enabled: true` / `cloud_secret` /
    `server_id` 从 09-12 起**只存在于下发的那一份**。原先这里读不出就静默退回模板 → 单机模式 →
    `STANDALONE_MEMBERSHIP = "admin"`——一台本该必须登录、按等级分权的现场机，因为记事本按 GBK
    另存了一次、缩进敲错一格、磁盘截断、0 字节，就**静默变成全功能管理员**，而 db.yaml / oss.yaml
    仍指着这家公司的真库真桶。`auth_provision` 为了防服务器下发 `enabled: false` 整份拒收，
    本机一份读不出的文件却走到逐字相同的终点——防住了服务器没防住磁盘。
    现在：不存在 = 从没下发过 = 正当单机，维持原状；存在但读不出 / 不是 dict / 没有 `enabled` 键
    = 判据坏了 → 打 `BROKEN_KEY` 记号，`current_identity` 按**已启用、未登录**处理并说清原因，
    人重新登录一次就会把它覆盖成好的。
    """
    base = _load_yaml("auth")
    try:
        from bll.config import user_config_dir

        path = user_config_dir() / "auth.yaml"
    except Exception as exc:  # noqa: BLE001 - 连数据盘在哪都算不出来：状态不明，不放行
        _LOG.error("算不出数据盘配置目录，按未登录处理：%s", exc)
        return _broken(base, "这台机器算不出数据盘的位置（config/app.yaml 的 data_root）")
    if not path.is_file():
        return base                     # 从没下发过，正当单机
    try:
        # 走同一份缓存（`_read_yaml_file`）：读不出 / 解析不出照样抛到下面，判据不变——
        # **不能**换成会跳过坏文件的 `bll.config._load_yaml`，那样坏文件就静默退回单机 admin
        from bll.config import _read_yaml_file

        sent = _read_yaml_file(path)
    except Exception as exc:  # noqa: BLE001 - 读不出 / 解析不出，都是「判据坏了」
        _LOG.error("数据盘上的账号配置读不出来，按未登录处理：%s（%s）", path, exc)
        return _broken(base, "这台机器数据盘上的账号配置读不出来（文件可能被别的程序改坏了）")
    # `enabled` 必须是一个真正的布尔：`enabled:` 后面空着（YAML 解析成 None）或写成别的类型，
    # 一样是「判据坏了」，不能顺着 falsy 滑进单机 admin。
    if not isinstance(sent, dict) or not isinstance(sent.get("enabled"), bool):
        _LOG.error("数据盘上的账号配置不完整（不是配置、或 enabled 不是布尔），按未登录处理：%s", path)
        return _broken(base, "这台机器数据盘上的账号配置不完整")
    merged = dict(base)
    merged.update({k: v for k, v in sent.items() if k not in _LOCAL_ONLY_KEYS})
    return merged


def _cfg(cfg: dict | None) -> dict:
    """归一配置来源：显式传入优先（测试注入用），否则现读 yaml。"""
    return dict(cfg) if cfg is not None else load_auth_config()


def _is_enabled(cfg: dict) -> bool:
    """缺省 false ⇒ 单机模式。只有显式 true 才启用鉴权。"""
    return bool(cfg.get("enabled", False))


def credential_path(cfg: dict | None = None) -> Path:
    """本地凭证文件路径。

    优先级：cfg 的 `credential_path`（测试重定向到 tmp_path 用）> cfg 的 `data_root`
    > `bll.config.data_root()`（安装目录 config/app.yaml 的 `data_root`，没有就缺省数据盘）。
    仓库目录内不落业务数据。

    第三级 2026-10-04 起不再自己读 app.yaml、自带一份缺省盘符：那是第三份「数据盘在哪」的判据，
    自检 / 截图 / pytest / 探针三道隔离都换不到它，凭据位置一直指着真数据盘。`bll.config.data_root()`
    同样只认安装目录那一份（不看数据盘上的 app.yaml，更不看下发的配置），「data_root 不许由服务器
    下发」这条不动——前两级 cfg 里的 `data_root` / `credential_path` 本来就只取安装目录那份 auth.yaml。
    """
    conf = _cfg(cfg)
    explicit = str(conf.get("credential_path") or "").strip()
    if explicit:
        return Path(explicit)
    root = str(conf.get("data_root") or "").strip()
    if not root:
        from bll.config import data_root

        return data_root() / "auth" / "credential.json"
    return Path(root) / "auth" / "credential.json"


# ---------- 身份 ----------

@dataclass(frozen=True)
class Identity:
    """当前身份。via: standalone(单机全权) | cloud(云令牌验签通过) | cache(未登录/已失效)。"""

    username: str
    membership: str
    via: str
    #: 这个人属于哪家客户公司（= 令牌里的 `s` = glassauth `servers.server_id`）。
    #: 单机模式与未登录时为空串。RDS 与 OSS 每家公司各一套，这是唯一的公司判别键。
    server_id: str = ""
    #: 未登录时的**中文原因**（令牌过期 / 配错了公司 / 根本没登录过）。
    #: 有身份时恒为空串。铁律 6：说不出为什么的「未登录」没法让人自己解决。
    why_not: str = ""
    #: 这个人在这家公司的能力（令牌里的 `c`，2026-09-29 知识库维护权限）；**None = 令牌里没有这一格**
    #: （账号服务还没升级 / 单机 / 未登录）。判据只在 `bll/auth/caps.py`，别在别处读它。
    caps: tuple[str, ...] | None = None
    #: 这个人在这家公司的限制（令牌里的 `l`，2026-10-20「只能看到被标记已确认的云文件夹」）；
    #: 没有限制 = 空元组。判据只在 `bll/auth/limits.py`，别在别处读它。
    limits: tuple[str, ...] = ()
    #: 这个人在这家公司的文件夹可见范围（令牌里的 `p`，2026-11-01「每一个人能看到和多少人相关的云文件夹」）：
    #: 能看「和这些人相关」的订单文件夹（`u:账号` / `n:姓名`，自己在最前）；**None = 全部**。
    #: 判据只在 `bll/auth/limits.py`，别在别处读它。
    scope: tuple[str, ...] | None = None
    #: 这个人在这家公司的岗位名（令牌里的 `r`，2026-11-02）；没岗位是空串。只用来显示。
    role: str = ""
    #: 这个岗位能用的功能键（令牌里的 `f`，`bll/auth/features.py` 的目录）；**None = 没岗位 = 不限**。
    #: 判据只在 `bll/auth/features.py`，别在别处读它。
    features: tuple[str, ...] | None = None

    @property
    def authenticated(self) -> bool:
        """是否算"有身份"。单机模式也算——它是有意为之的全权状态，不是未登录。"""
        return self.via in ("standalone", "cloud")

    @property
    def label(self) -> str:
        """可展示文案，如「张三（专业）」「本机（管理员）」；未登录显示「未登录」。"""
        if not self.authenticated:
            return "未登录"
        if not self.username:
            return membership_label(self.membership)
        return f"{self.username}（{membership_label(self.membership)}）"

    def can(self, level: str) -> bool:
        """是否达到 level（basic < pro < admin）。

        未登录一律 False——包括 can("basic")：没身份就不是"基础用户"，是没有用户。
        """
        return self.authenticated and rank_at_least(self.membership, level)


_ANONYMOUS = Identity(username="", membership="basic", via="cache",
                      why_not="还没登录公司账号。")


def _anonymous(why: str) -> Identity:
    return Identity(username="", membership="basic", via="cache", why_not=why)


# ---------- 凭证文件读写 ----------

def _read_credential(path: Path) -> dict:
    """读凭证文件；不存在或坏文件一律当"没有凭证"，不抛。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        _LOG.warning("凭证文件读取失败，按未登录处理：%s（%s）", path, exc)
        return {}


def _write_credential(path: Path, data: dict) -> None:
    """原子写凭证文件（先写临时文件再 replace），并尽力收紧到仅当前用户可读。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(tmp, 0o600)  # Windows 上只切只读位，尽力而为，见文件头踩坑
    except OSError as exc:
        _LOG.warning("凭证文件权限收紧失败（不影响功能）：%s", exc)
    os.replace(tmp, path)


def touch_credential(cfg: dict | None = None) -> None:
    """「刷新配置」成功回连过账号服务之后，把凭证的 `saved_at` 更新到现在。

    `cache_ttl_s` 那道闸门要的是「至少每 N 天回连一次」——刷新配置就是一次回连，
    不更新的话超过 N 天顶栏仍会说「离线太久了」。没有凭证 / 写不了只记日志，不抛。
    """
    conf = _cfg(cfg)
    path = credential_path(conf)
    cred = _read_credential(path)
    if not cred.get("token"):
        return
    cred["saved_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        _write_credential(path, cred)
    except OSError as exc:
        _LOG.warning("凭证 saved_at 更新失败：%s（%s）", path, exc)


def read_credential(cfg: dict | None = None) -> dict:
    """本地凭证的内容（会话令牌、账号名、公司标识…）。没有凭证返回空 dict，不抛。

    给 `provision.refresh_provision` 用：「刷新配置」要拿 `session_token` 重拉，
    不必再让人输一遍密码。**这里不做任何鉴权判定**——那是 `current_identity` 的事。
    网页版（2026-10-26）绑了请求上下文时交的是那一份（不碰磁盘），`display_name` / `shown_name` /
    `bll/brain/session.py` 都经这里拿，所以一并按人生效。
    """
    ctx = _request_context()
    if ctx is not None:
        return ctx.credential()
    return _read_credential(credential_path(_cfg(cfg)))


def display_name(cfg: dict | None = None) -> str:
    """现在登录的这个人的中文姓名（登录 / 换令牌时从账号服务 profile 记下来的）。没有就空串。

    **只给显示用**（2026-09-30：规则提议写明是谁交的，审核的人分得清）；判权一律看令牌，不看它。
    凭证里的账号名与现在的身份对不上（换了人登录、凭证是别人的）就不认。"""
    try:
        who = current_identity(cfg)
        if who.via != "cloud":
            return ""
        cred = read_credential(cfg)
        if str(cred.get("username") or "") != who.username:
            return ""
        return str(cred.get("name") or "").strip()
    except Exception:  # noqa: BLE001 - 显示用的东西取不到就不显示
        return ""


def shown_name(who: Identity | None = None, cfg: dict | None = None) -> str:
    """界面上怎么称呼现在这个人（2026-10-21 用户：「把用户名显示成实际名字，而非账号本身」）。

    登录了公司账号：账号服务记下的中文姓名（登录 / 换令牌时记进凭证，同 `display_name`）；没记下（老凭证、
    账号服务那边没填姓名）才退回登录账号。单机模式是「本机」；没登录是空串。**只给显示用**，判权一律看令牌。
    给了 `who` 就不再算一遍身份（侧栏刷身份时手上已经有了）。"""
    try:
        who = who if who is not None else current_identity(cfg)
    except Exception:  # noqa: BLE001 - 显示用的东西取不到就不显示
        return ""
    if not who.authenticated:
        return ""
    if who.via != "cloud":
        return who.username
    try:
        cred = read_credential(cfg)
    except Exception:  # noqa: BLE001
        cred = {}
    if str(cred.get("username") or "") == who.username:
        name = str(cred.get("name") or "").strip()
        if name:
            return name
    return who.username


def password_initial(cfg: dict | None = None) -> bool:
    """现在登录的这个人的密码是不是统一的初始密码（2026-11-26 用户：「告诉用户现在的密码是所有账号初始时一致的」）。

    登录 / 换令牌时账号服务回的那一格记进凭证（`save_session` / `refresh_token`）；网页版绑了上下文时是这个人那一份。
    凭证不是现在这个人的、没登录、单机模式一律 False。**只给显示用**，不参与任何判权。"""
    try:
        who = current_identity(cfg)
        if who.via != "cloud":
            return False
        cred = read_credential(cfg)
        return str(cred.get("username") or "") == who.username and bool(cred.get("password_initial"))
    except Exception:  # noqa: BLE001 - 显示用的东西取不到就不显示
        return False


def clear_password_initial(cfg: dict | None = None) -> None:
    """本人改好密码之后把凭证里那一位清掉（网页版那一份在会话行上，由网页服务端清）。写不了只记日志。"""
    if _request_context() is not None:
        return
    conf = _cfg(cfg)
    path = credential_path(conf)
    cred = _read_credential(path)
    if not cred.get("password_initial"):
        return
    cred["password_initial"] = False
    try:
        _write_credential(path, cred)
    except OSError as exc:
        _LOG.warning("凭证里的初始密码那一位清不掉：%s（%s）", path, exc)


def _cache_still_valid(saved_at: str, cache_ttl_s: object, now: datetime) -> bool:
    """离线沿用闸：凭证存盘超过 cache_ttl_s 就不再认，即使令牌本身还没过期。

    用途：令牌有效期可能长达 30 天，而现场可能希望"至少每 N 天回连一次账号服务"。
    ttl 缺省/<=0/无法解析 ⇒ 不额外限制（只看令牌自己的有效期）。
    """
    try:
        ttl = float(cache_ttl_s)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return True
    if not math.isfinite(ttl) or ttl <= 0:
        # NaN / inf 与「解析不了」同类：不额外限制。**别让它往下走**——`timedelta(seconds=nan)`
        # 会抛 ValueError，而这里在取身份的路上，抛出去的表现就是「点了没反应」。
        return True
    try:
        saved = datetime.fromisoformat(str(saved_at))
    except (TypeError, ValueError):
        return True  # 老凭证没记存盘时间：不因此把人踢下线
    return now <= saved + timedelta(seconds=ttl)


# ---------- 对外 API ----------

def current_identity(cfg: dict | None = None) -> Identity:
    """判定当前身份。完整口径见文件头「权限判定口径」。"""
    ctx = _request_context()
    if ctx is not None:
        # 网页版（2026-10-26，`bll/context.py`）：这一次请求的人，由网页服务端用本厂 cloud_secret 验过签的
        # gls1 拼出来。电脑版从不绑上下文，恒走不到这里
        return ctx.identity
    conf = _cfg(cfg)
    broken = str(conf.get(BROKEN_KEY) or "").strip()
    if broken:
        # 下发过、但那份配置现在读不出：**不许退回单机 admin**，按未登录处理并把原因说出来
        return _anonymous(f"{broken}，按未登录处理。")
    if not _is_enabled(conf):
        return Identity(
            username=STANDALONE_USERNAME,
            membership=STANDALONE_MEMBERSHIP,
            via="standalone",
        )

    cred = _read_credential(credential_path(conf))
    token = str(cred.get("token") or "")
    if not token:
        return _ANONYMOUS

    claims = verify_gls1(str(conf.get("cloud_secret") or ""), token)
    if claims is None:
        _LOG.info("本地凭证验签不通过或已过期，按未登录处理")
        return _anonymous("登录已过期，或本机的验签密钥与账号对不上。")

    # **公司必须对得上**（2026-09-12 补）。在此之前 `server_id` 解出来就扔了，全仓无人读：
    # 于是判据只剩「用本机这把 cloud_secret 验得过」，而一份 auth.yaml 一旦被复制到另一家
    # （换机、照着填、帮别人装机），两家密钥相同 → 互相的令牌都能登进对方的客户端。
    # 而 db.yaml / oss.yaml 是**按公司分目录下发**的，于是「登进来的人属于哪家」与
    # 「他手里的库和桶属于哪家」可以不一致，且没有任何一处会报警。
    # 服务器那边分得再干净，客户端也得认得出自己被配错了公司——这是闭环的最后一环。
    want_sid = str(conf.get("server_id") or "").strip()
    got_sid = str(claims.get("server_id") or "").strip()
    if want_sid and want_sid != got_sid:
        _LOG.warning("令牌里的公司(%s)与本机配置(%s)对不上，按未登录处理", got_sid, want_sid)
        return _anonymous("这台机器配的是另一家公司的账号服务，你的账号不属于这家。")

    if not _cache_still_valid(str(cred.get("saved_at") or ""), conf.get("cache_ttl_s"), datetime.now()):
        _LOG.info("本地凭证超出离线沿用时长（cache_ttl_s），需要重新登录")
        return _anonymous("离线太久了，本机的登录已经失效。")

    # 等级与能力都取签过名的令牌，不取凭证文件里的自述字段（文件用户可改）
    return Identity(
        username=claims["username"],
        membership=claims["membership"],
        via="cloud",
        server_id=got_sid,
        caps=claims.get("caps"),
        limits=claims.get("limits") or (),
        scope=claims.get("people"),
        role=str(claims.get("role") or ""),
        features=claims.get("features"),
    )


def standalone_diagnosis(cfg: dict | None = None) -> str:
    """单机模式下**为什么没在用公司账号**，一句中文人话。非单机时返回空串。

    2026-09-18 用户报「在其他电脑上使用应用的时候会出现此机器没有登陆过公司账号的问题，
    分明已经登录了」。查下来是这么回事：`current_identity` 里**只有单机这一条分支
    不带 `why_not`**（其余每一条都带），于是 `company_db_login_gate` 只能退回那句通用的
    「这台机器还没登录过公司账号」——**而单机模式这条路根本不看凭据文件**，
    人登录过与没登录过，它说的是同一句话。那句话对登录过的人来说就是假的（铁律 6）。

    分得出来：**登录成功会在 `<data_root>/auth/credential.json` 留下凭据**，而
    「启用账号系统」这件事写在**另一份**文件 `<data_root>/config/auth.yaml` 里
    （由登录那一步下发）。两份都看一眼，就能说清到底卡在哪一步：
    - 凭据在、配置不在 → 登过了，但这台机器没读到那份启用配置（多半是 `data_root`
      指错了地方，或者那次登录只拿到了一半）；
    - 两份都不在 → 真的没登录过。
    路径一律**点名写出来**，这类问题最后都是靠「到底找的是哪个目录」定位的
    （同 data_root 那条：不说清指向哪儿，人只能猜）。
    """
    conf = _cfg(cfg)
    if _is_enabled(conf):
        return ""
    try:
        from bll.config import data_root, user_config_dir

        where = user_config_dir() / "auth.yaml"
        data_root()                     # 算不出数据盘的位置就在这一句抛，下面说这件事本身
    except Exception as exc:  # noqa: BLE001 - 连数据盘都算不出来，说这件事本身
        return f"这台机器算不出数据盘的位置（config/app.yaml 的 data_root）：{exc}"
    cred = credential_path(conf)
    said = f"这台机器现在跑在单机模式：没有在 {where} 读到启用公司账号的配置。"
    if cred.is_file():
        return (said + f"　但 {cred} 在，说明这台机器登录过。"
                "多半是两种情况：config/app.yaml 的 data_root 指到了别的目录（换机换盘最常见），"
                "或者那次登录只取回了一半配置。")
    return said + "　凭据文件也不在，看起来是真的还没登录过。"


def can(level: str, cfg: dict | None = None) -> bool:
    """便捷等级判定：当前身份是否达到 level（basic < pro < admin）。"""
    return current_identity(cfg).can(level)


def can_admin(cfg: dict | None = None) -> bool:
    """只给管理员的动作（导入成本模型价表、删价目表里的行，2026-10-14 收成这一处）。

    单机模式（没启用账号）恒为真——那种形态下本来就只有运营自己在用，老机器行为逐字不变；
    启用账号时要 admin。判不出来由调用方按「没有权限」处理（fail closed，同看价闸门）。
    """
    identity = current_identity(cfg)
    if identity.via == "standalone":
        return True
    return identity.can("admin")


def can_see_price(cfg: dict | None = None) -> bool:
    """单价/金额字段的**账号维**可见性。

    单机模式 True；启用鉴权时需 pro 及以上。
    注意：这不包含「下车间视图一律不显示价格」那一维——那是视图属性，由页面自己
    控制（详见文件头「价格口径」）。最终是否显示 = 视图允许 AND 本函数 True。
    """
    identity = current_identity(cfg)
    if identity.via == "standalone":
        return True
    return identity.can(PRICE_LEVEL)


def logout(cfg: dict | None = None) -> None:
    """删除本地凭证文件（幂等：本来就没有也不报错），并**尽力**通知服务器登出。

    远端登出是尽力而为：连不上、超时、服务器不认，都只记日志——本机凭证删掉才是「登出」
    这件事的本体；会话在服务器上到期自然失效（30 天）。
    """
    conf = _cfg(cfg)
    path = credential_path(conf)
    cred = _read_credential(path)
    session = str(cred.get("session_token") or "")
    base_url = str(conf.get("base_url") or "").strip().rstrip("/")
    if session and base_url and not base_url.startswith("TODO"):
        try:
            httpx.post(f"{base_url}{_LOGOUT_PATH}", headers={"X-Token": session},
                       timeout=5.0, trust_env=False)
        except Exception as exc:  # noqa: BLE001 - 远端登出失败不该拦住本机登出
            _LOG.info("远端登出没成功（不影响本机登出）：%r", exc)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        _LOG.warning("凭证文件删除失败：%s（%s）", path, exc)
        raise AuthError("退出登录失败，本地凭证文件删不掉") from exc


def save_session(*, username: str, token: str, session_token: str = "",
                 server_id: str = "", display_name: str = "", password_initial: bool = False,
                 cfg: dict | None = None) -> Identity:
    """把一次登录的结果存成本地凭证并返回身份。验签不过 / 公司对不上抛 AuthError。

    给 `provision.login_and_provision` 用：那条路自己发登录请求（因为要用同一个会话接着取
    四份配置），拿到令牌之后由这里统一落盘——**判据与 `login()` 逐条相同**，
    两条路不能一条严一条松。

    存凭证放在配置落盘**之后**是有意的：顺序反过来的话，某一份配置取不回来就会留下一个
    「登录了但配置没齐」的半成品，而界面只会显示「已登录」。
    """
    conf = _cfg(cfg)
    claims = verify_gls1(str(conf.get("cloud_secret") or ""), token)
    if claims is None:
        raise AuthError("账号服务下发的凭证本机验证不通过")
    want_sid = str(conf.get("server_id") or "").strip()
    got_sid = str(claims.get("server_id") or "").strip()
    if want_sid and want_sid != got_sid:
        raise AuthError("这台机器配的是另一家公司的账号服务，你的账号不属于这家")
    membership = claims["membership"] or "basic"
    resolved_name = claims["username"] or str(username or "")
    _write_credential(
        credential_path(conf),
        {
            "token": token,
            "session_token": session_token,
            "username": resolved_name,
            "membership": membership,
            "server_id": got_sid or str(server_id or ""),
            "expires_at": peek_gls1_expires(token),
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            # 账号服务 profile 里的中文姓名（2026-09-30）：只用来**显示**谁交的规则提议，不参与任何判权
            "name": str(display_name or ""),
            # 现在的密码是不是统一的初始密码（2026-11-26，`bll/auth/password.py`）：只用来告诉人，不参与判权
            "password_initial": bool(password_initial),
        },
    )
    return Identity(username=resolved_name, membership=membership, via="cloud",
                    server_id=got_sid or str(server_id or ""), caps=claims.get("caps"),
                    limits=claims.get("limits") or (), scope=claims.get("people"),
                    role=str(claims.get("role") or ""), features=claims.get("features"))


def _rejection_detail(resp) -> str:
    """登录被拒时服务器附带的中文原因（glassauth 的 `detail`）。拿不到返回空串。"""
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001 - 不是 JSON 就当没给原因
        return ""
    detail = data.get("detail") if isinstance(data, dict) else ""
    return str(detail or "").strip()


def login(username: str, password: str, cfg: dict | None = None) -> Identity:
    """账号密码登录：POST <base_url>/api/auth/login → 存本地凭证 → 返回 Identity。

    失败抛 AuthError（消息已是中文人话）。异常类名与堆栈只进日志，不给用户看。
    """
    conf = _cfg(cfg)
    username = str(username or "").strip()
    if not username or not password:
        raise AuthError("账号和密码没填全")

    base_url = str(conf.get("base_url") or "").strip().rstrip("/")
    if not base_url or base_url.startswith("TODO"):
        raise AuthError("还没有配置账号服务地址（config/auth.yaml）")
    # 白名单在**发口令之前**也要查一次（复核 2026-09-13 审出）：下发校验只管服务器给的那份，
    # 人手改数据盘 auth.yaml 的 base_url 一样能把账号口令送去别的主机——而这套口令是
    # GlassApp / 明言大脑共用的。
    from bll.auth.auth_provision import base_url_allowed

    if not base_url_allowed(base_url):
        _LOG.warning("账号服务地址不在白名单里，不发口令：%s", base_url)
        raise AuthError("本机配置的账号服务地址（config/auth.yaml 的 base_url）不在授权名单里，"
                        "为安全起见不会把账号口令发过去")

    try:
        timeout_s = float(conf.get("timeout_s") or _DEFAULT_TIMEOUT_S)
    except (TypeError, ValueError):
        timeout_s = _DEFAULT_TIMEOUT_S

    try:
        resp = httpx.post(
            f"{base_url}{_LOGIN_PATH}",
            json=login_payload(username, password),
            timeout=timeout_s,
            trust_env=False,  # Windows 系统代理会劫持鉴权请求，见文件头踩坑
        )
    except httpx.HTTPError as exc:
        _LOG.warning("登录请求失败：%r", exc)
        from bll.errtext import CERT_SAID, cert_failed

        raise AuthError(CERT_SAID if cert_failed(exc) else "连不上账号服务") from exc

    status = int(getattr(resp, "status_code", 0))
    if status in (400, 401, 403, 429):
        _LOG.info("登录被拒绝：HTTP %s", status)
        # 服务器给了中文原因就照说（glassauth 的 403 是「账号已停用」，不是密码错——
        # 被停用的人一直重输密码是折磨；429 是失败次数太多、账号锁着，2026-11-04 安全评估）；没给才用泛泛那句。
        raise AuthError(_rejection_detail(resp) or "账号或密码不对")
    if status != 200:
        _LOG.warning("账号服务异常响应：HTTP %s", status)
        raise AuthError(f"账号服务返回异常（状态码 {status}）")

    try:
        data = resp.json()
    except ValueError as exc:
        _LOG.warning("登录响应不是合法 JSON：%r", exc)
        raise AuthError("账号服务返回异常") from exc
    if not isinstance(data, dict):
        raise AuthError("账号服务返回异常")

    profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    # gls1 令牌在 profile.server_token（公司契约）；顶层 token 是云端会话 token，
    # 单机的 ERPF 验不了它，只留档不用于鉴权。
    gls1 = str(profile.get("server_token") or "")
    top_token = str(data.get("token") or "")
    if not gls1 and top_token.startswith("gls1."):
        gls1 = top_token
    if not gls1:
        # 账号没在名册里绑定本系统 ⇒ 云端只发了会话 token，本机离线验不了签。
        # 与其"登录成功但立刻显示未登录"，不如当场说清楚。
        _LOG.warning("账号服务未下发 gls1 令牌，账号可能未绑定服务器名册")
        raise AuthError("账号未开通本系统的使用权限")

    # 存盘前先本机验一次签：cloud_secret 配错的话，登录会"成功"但下一秒
    # current_identity 判未登录——那种静默不一致最难查，宁可当场报错。
    claims = verify_gls1(str(conf.get("cloud_secret") or ""), gls1)
    if claims is None:
        _LOG.warning("下发的 gls1 令牌本机验签不通过（cloud_secret 不匹配或令牌已过期）")
        raise AuthError("账号服务下发的凭证本机验证不通过")

    # 公司也要对得上，理由与 current_identity 里那段相同。**这里必须一起判**：
    # 只在取身份时判的话，人会看到「登录成功」然后下一秒显示未登录——正是上面那条注释
    # 要防的那种静默不一致，只是换了个触发原因。
    want_sid = str(conf.get("server_id") or "").strip()
    got_sid = str(claims.get("server_id") or "").strip()
    if want_sid and want_sid != got_sid:
        _LOG.warning("登录账号所属公司(%s)与本机配置(%s)对不上", got_sid, want_sid)
        raise AuthError("这台机器配的是另一家公司的账号服务，你的账号不属于这家")

    # 等级与账号名以签过名的令牌为准，profile 只作兜底
    membership = claims["membership"] or str(profile.get("membership") or "basic")
    resolved_name = claims["username"] or str(profile.get("username") or username)
    _write_credential(
        credential_path(conf),
        {
            "token": gls1,
            "session_token": top_token,
            "username": resolved_name,
            "membership": membership,
            "server_id": got_sid,
            "expires_at": peek_gls1_expires(gls1),
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            "password_initial": data.get("password_initial") is True,
        },
    )
    return Identity(username=resolved_name, membership=membership, via="cloud",
                    server_id=got_sid, caps=claims.get("caps"), limits=claims.get("limits") or (),
                    scope=claims.get("people"), role=str(claims.get("role") or ""),
                    features=claims.get("features"))


def login_payload(username: str, password: str) -> dict:
    """登录请求体（两条登录路共用）。`client_version`（2026-10-20）= 这一版的版本号：账号服务据此拦下
    不认得某条限制的老电脑版（`server/limits.py` 的 `MIN_DESKTOP`）。老账号服务不认这一格、照收不误。"""
    from bll.version import VERSION

    return {"username": username, "password": password, "client": "desktop", "client_version": VERSION}


_PROFILE_PATH = "/api/auth/profile"


def session_headers(session: str) -> dict:
    """带着留着的登录会话去账号服务（换令牌、取私有配置）时的请求头：会话 + 这一版的版本号（2026-12-15）。

    账号服务按公司设了电脑版最低版本（GlassApp `server/client_floor.py`：落后最新版几版以内，跟着发版往后挪），
    换令牌、取私有配置时也查。不报版本号它只认**登录那一刻**记下的版本——登录之后自动升级上来的电脑版会被当成老版本拦下，
    得重新登录一次。老账号服务不认这个头、照收不误。"""
    from bll.version import VERSION

    return {"X-Token": session, "X-Client-Version": VERSION}


def refresh_token(cfg: dict | None = None, *, transport: httpx.BaseTransport | None = None,
                  timeout_s: float = 8.0) -> tuple[bool, str]:
    """用留着的会话向账号服务换一张新的 gls1 令牌（2026-09-29，知识库维护权限按人按公司分发）。

    为什么要有它：令牌只在登录时拿一次，而能力（`c`）是管理员随时会改的——不换令牌，改了权限的人
    得重新输一遍密码才生效。账号服务的 `/api/auth/profile` 每次都按**现在**的授权签一张新的
    （授权撤了立刻拿不到），所以启动时（后台）与「刷新配置」时各换一次就够。

    判据与登录**逐条相同**（同 `save_session` 那条口径：两条路不能一条严一条松）：新令牌本机验签过、
    公司对得上才落盘；否则一个字不动、旧令牌照用。成功时顺手记下这一刻（`saved_at`）——这就是一次回连。
    返回 (换成了没有, 没换成时的一句人话)。单机 / 没登录过 / 没留会话 = 不去敲服务器。
    """
    conf = _cfg(cfg)
    if not _is_enabled(conf):
        return False, ""
    path = credential_path(conf)
    cred = _read_credential(path)
    session = str(cred.get("session_token") or "")
    if not session:
        return False, "这台机器没有留着登录会话。"
    base = str(conf.get("base_url") or "").strip().rstrip("/")
    try:
        from bll.auth.auth_provision import base_url_allowed

        allowed = bool(base) and not base.startswith("TODO") and base_url_allowed(base)
    except Exception:  # noqa: BLE001 - 判不了就不送会话出去
        allowed = False
    if not allowed:
        return False, "本机配置的账号服务地址不能用。"
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.get(base + _PROFILE_PATH, headers=session_headers(session))
    except httpx.HTTPError as exc:
        _LOG.info("换令牌时连不上账号服务：%r", exc)
        from bll.errtext import CERT_SAID, cert_failed

        return False, (CERT_SAID + "。") if cert_failed(exc) else "连不上账号服务。"
    if resp.status_code in (401, 403):
        return False, "公司账号的登录已经过期了。"
    if resp.status_code != 200:
        return False, f"换令牌失败（账号服务返回 {resp.status_code}）。"
    try:
        body = resp.json()
        profile = body.get("profile") or {}
    except (ValueError, AttributeError):
        return False, "账号服务回的不是能读的内容。"
    gls1 = str(profile.get("server_token") or "")
    claims = verify_gls1(str(conf.get("cloud_secret") or ""), gls1) if gls1 else None
    if claims is None:
        return False, "账号服务下发的凭证本机验证不通过。"
    want_sid = str(conf.get("server_id") or "").strip()
    got_sid = str(claims.get("server_id") or "").strip()
    if want_sid and want_sid != got_sid:
        return False, "这台机器配的是另一家公司的账号服务，你的账号不属于这家。"
    cred.update({
        "token": gls1,
        "username": claims["username"] or str(cred.get("username") or ""),
        "membership": claims["membership"] or "basic",
        "server_id": got_sid,
        "expires_at": peek_gls1_expires(gls1),
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "name": str(profile.get("name") or cred.get("name") or ""),
        # 2026-11-26：管理员重置过、或本人在别处改了，换令牌时跟着换（账号服务只在是的时候才写这一格，没有 = 不是）
        "password_initial": body.get("password_initial") is True,
    })
    try:
        _write_credential(path, cred)
    except OSError as exc:
        _LOG.warning("新令牌写不进凭证文件：%s（%s）", path, exc)
        return False, "新令牌写不进本机。"
    return True, ""
