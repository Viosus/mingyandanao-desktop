# -*- coding: utf-8 -*-
"""登录公司账号，自动拉取**账号配置本身**（auth.yaml）——「上线账号系统」的鸡生蛋那一步。

来历（2026-09-12 用户「马上要上线账号系统，需要给每一个运营人员和销售人员配一个账号」）
------------------------------------------------------------------------------------
`enabled` 与 `cloud_secret` 原先只能手工填进安装目录的 `config/auth.yaml`。于是「启用鉴权」
这件事必须一台台机器去改文件——而这两样恰恰是**跟着公司走**的：RDS 与 OSS 每家客户公司各一套，
`cloud_secret` 也是每家一把（= glassauth `servers` 名册里那一行的 `secret`）。
llm/db/oss 三份配置早就走下发了（`bll/auth/provision.py` 通用通道），这一份补上第四条。

上线动作因此变成：管理员在服务器上放一份 `/opt/erpf/private/<公司>/auth.yaml`，
每台机器第一次登录就启用了鉴权，**客户端不必重新发版**。

拒收规则（整份拒收，一个字都不落盘）
----------------------------------
这份配置比另外三份更要命——它决定「谁算登录成功」。所以校验比它们更严：
- 必须是 dict；
- **`enabled` 必须是真**。这一条是**承重的**，措辞别软化：`enabled: false` →
  `service._is_enabled` 为假 → 走单机模式 → `STANDALONE_MEMBERSHIP = "admin"`，
  于是**全员满权限、单价金额与财务明细全开**。换句话说，收下一份 `enabled: false`
  等于让服务器一句话把所有客户端的鉴权关掉。以后谁觉得「太严了放宽点」，先读这一段。
- `cloud_secret` 非空且不是 `TODO(plant)` 占位；
- `server_id` 非空——**没有它客户端就认不出自己被配错了公司**（见 service.current_identity）；
- **`cache_ttl_s` 夹逼**：必须是数字、必须 > 0、必须 <= `_MAX_CACHE_TTL_S`（代码里写死）。
  这条不是「设大了不好」：`service._cache_still_valid` 里 `ttl <= 0`（以及任何解析不了的值）
  是**「关掉这道闸门」的哨兵值**。服务器只要下发 `cache_ttl_s: 0`，「至少每 N 天回连一次账号
  服务」就在所有客户端上静默关掉，此后只剩令牌自身的有效期（可长达 30 天）——
  **账号被停用、人离职之后，那台机器还能离线用满令牌的整个周期，且没有任何提示**。
  上限写死在代码里而不是配置里，理由同 `db_provision` 文件头那句：
  **「配置可改的白名单等于没有白名单」**。本机自己填 0 仍然允许（那是人对自己机器的选择），
  这里管的只是「服务器能不能替所有人做这个决定」。
- `timeout_s` 同形但轻得多（设大了只是登录卡很久，不是闸门），也夹一下上限。
- `base_url` 若给出，host 必须在**代码级白名单**里（`_ALLOWED_HOSTS`）。
  **不用「必须与当前 base_url 同 host」**——那条会死锁：换备案域名那天，新地址只能靠下发送达，
  而下发本身被「必须同 host」挡住，于是又要一台台手工改文件，正是这轮下发要消掉的痛点。
  白名单的迁移路径是可控的两步：先发一版把新域名加进白名单的客户端，再切服务器配置。
  写法与 `db_provision` / `llm_provision` 一致，免得同一件事在仓库里有两种形状。
- 不许带 `maintenance` / `credential_path` / `data_root`：第一个是本机维护口令哈希，后两个都决定
  凭证往哪写（`credential_path()` 先看 `credential_path`、再看 `data_root`），服务器不该有替客户端
  决定这些的权（`service._LOCAL_ONLY_KEYS` 在读取侧也挡了一道，这里再挡一次是因为
  「落盘了但不生效」比「根本没落盘」更难查）。
- **白名单不只在下发时查**：`service.login` / `provision.login_and_provision` / `refresh_provision`
  发口令之前也用 `base_url_allowed` 查一次——人手改数据盘 auth.yaml 一样能把口令送去别处。
  回环地址（127.0.0.1 / localhost）放行：那是开发与自托管形态，口令发给本机不构成外泄面。

**下发的密钥要当场验一次**：拿新的 `cloud_secret` 去验刚登录拿到的那个 gls1 令牌，验不过就说明
服务器上的名册与这个账号对不上——这时候落盘只会让人下次启动发现自己登不进去，
不如当场整份拒收并说清（铁律 3 / 6）。这一步在 `login_and_provision` 里做，不在校验器里
（校验器只看文本，拿不到令牌）。
"""

from __future__ import annotations

import math

import yaml

#: `data_root` 也禁：`service.credential_path()` 会拿它决定凭证往哪写，不挡就绕过了 `credential_path` 那条
_FORBIDDEN_KEYS = ("maintenance", "credential_path", "data_root")
_PLACEHOLDERS = ("", "TODO(plant)", "TODO")

#: 账号服务允许的主机。**代码级白名单，不从配置读**（同 db_provision / llm_provision）。
#: 那台阿里云 ECS 的裸 IP，加上公司买下、正在备案的明言大脑域名（2026-11-26 买的；2026-12-12 先加进白名单、发一版，
#: 备案号下来、域名解析到那台 ECS 之后才切服务器下发的 auth.yaml——先发后切，没升级的电脑才不会被锁在外面）。
#: 只认这两个确切的名字，不认子域名：手机 App 备案时后台域名只报了光秃秃的 mingyandanao.com。
#: 老 IP 一直留着：没升级的电脑与 Win7 那几台记着的是 IP。
_ALLOWED_HOSTS = ("106.15.230.133", "mingyandanao.com", "www.mingyandanao.com")
#: 后缀名单**故意留空**——绝不预填一个后缀：写一个后缀，等于把它下面任何一个子域名都放进来。
_ALLOWED_HOST_SUFFIXES: tuple[str, ...] = ()

#: 离线沿用时长的上限（秒）。写死在代码里，理由见文件头。30 天 = 令牌本身的最长有效期，
#: 再长就没有意义了（令牌自己先过期）。
_MAX_CACHE_TTL_S = 30 * 24 * 3600
#: 登录超时上限（秒）。不是闸门，只是别让人对着一个转三分钟的界面干等。
_MAX_TIMEOUT_S = 120


#: 这几台主机一律走加密连接（2026-11-09 安全评估第二期）。那台 ECS 443 上的站有正规证书
#: （Let's Encrypt 的 IP 证书，6 天一换、自动续），账号服务（/api/auth/）、私有配置（/erpf-private/）、
#: 下载页与更新清单（/erpf/）、明言大脑服务器（/sales/）都转过去了。
#: **写死在代码里，同浏览器的 HSTS 预载**：配置里写的是 http 也按 https 连——老电脑数据盘上那份 auth.yaml、
#: brain.yaml 是装机那天抄下来的 http，不靠服务器一份份改。只换没写端口（或写 80）的 http，
#: 写了别的端口的照原样（那是另一套服务），回环地址不在名单里（开发机与网页版服务端连本机的 8630）。
#: 明言大脑的域名（2026-12-12 加）一开站就是 https，写成 http 的同样换过去。
_HTTPS_ONLY_HOSTS = ("106.15.230.133", "mingyandanao.com", "www.mingyandanao.com")


def secure_url(url: str) -> str:
    """名单上的主机写成 http 的换成 https，别的原样交回（不抛）。"""
    from urllib.parse import urlsplit, urlunsplit

    text = str(url or "").strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return text
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() != "http" or host not in _HTTPS_ONLY_HOSTS or "@" in parts.netloc:
        return text
    if port not in (None, 80):
        return text
    return urlunsplit(("https", host, parts.path, parts.query, parts.fragment))


def _host_of(url: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(str(url or "").strip()).hostname or "").lower()


#: 回环地址：开发机 / 自托管把账号服务跑在本机的形态，口令发给自己不构成外泄面
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _host_allowed(host: str) -> bool:
    h = (host or "").strip().lower()
    if not h:
        return False
    if h in _ALLOWED_HOSTS or h in _LOOPBACK_HOSTS:
        return True
    return any(h.endswith(sfx) and len(h) > len(sfx) for sfx in _ALLOWED_HOST_SUFFIXES)


def base_url_allowed(url: str) -> bool:
    """这个账号服务地址能不能把账号口令发过去。给 service.login 与 provision 两条路在发口令前查。"""
    return _host_allowed(_host_of(url))


def _clamp(cfg: dict, key: str, upper: int, what: str) -> str:
    """数字项夹逼：不是数字 / <= 0 / 超上限都拒收。返回中文原因，合规返回空串。

    **`<= 0` 必须拒**：它在 `service._cache_still_valid` 里是「关掉这道闸门」的哨兵值。
    本机自己填 0 是人对自己机器的选择，服务器替所有人填 0 不是。
    """
    if key not in cfg:
        return ""                       # 没下发就用本机的，正常
    raw = cfg[key]
    if isinstance(raw, bool):
        # YAML 的 true/false 在 Python 里是 int 的子类，float(True) == 1.0 会被当成「1 秒」放过
        return f"下发的{what}（{key}）是 {raw}，不是一个数字，已拒收。"
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return f"下发的{what}（{key}）不是一个数字，已拒收。"
    if not math.isfinite(value):
        # `.nan` / `.inf` 能过 <= 0 与 > 上限两道比较，然后在客户端 `timedelta(seconds=nan)` 处抛出来
        return f"下发的{what}（{key}）不是一个有限的数字，已拒收。"
    if value <= 0:
        return f"下发的{what}（{key}）是 {cfg[key]}，那会把这道闸门整个关掉，已拒收。"
    if value > upper:
        return f"下发的{what}（{key}）是 {cfg[key]} 秒，超过了允许的上限 {upper} 秒，已拒收。"
    return ""


def validate_auth_yaml(text: str) -> tuple[dict | None, str]:
    """校验服务器下发的账号配置。不合规整份拒收，理由用中文说清。"""
    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError:
        return None, "服务器下发的内容不是合法的配置格式，已拒收。"
    if not isinstance(cfg, dict):
        return None, "服务器下发的内容不是配置文件，已拒收。"

    for key in _FORBIDDEN_KEYS:
        if key in cfg:
            return None, f"下发的账号配置里带了「{key}」，这一项只能由本机决定，已整份拒收。"
    if not bool(cfg.get("enabled", False)):
        # 这条拒收是承重的，见文件头：enabled: false = 单机模式 = 全员 admin = 价格财务全开
        return None, ("下发的账号配置是关闭状态（enabled: false）。收下它等于把这台机器退回"
                      "单机模式——那种模式下所有人都是管理员，单价、金额、客户财务明细全都可见。"
                      "已整份拒收。")
    secret = str(cfg.get("cloud_secret") or "").strip()
    if secret in _PLACEHOLDERS or secret.startswith("TODO"):
        return None, "下发的账号配置里没有填验签密钥（cloud_secret），已拒收。"
    sid = str(cfg.get("server_id") or "").strip()
    if not sid:
        return None, ("下发的账号配置里没有写公司标识（server_id），已拒收"
                      "——没有它，这台机器认不出自己配的是哪一家公司。")

    sent_base = str(cfg.get("base_url") or "").strip()
    if sent_base and not _host_allowed(_host_of(sent_base)):
        return None, (f"下发的账号配置把账号服务指到了不在授权名单里的地址"
                      f"（{_host_of(sent_base) or '未提供'}），已整份拒收。")
    brain = cfg.get("brain_base_url")
    if brain is not None and (not isinstance(brain, str) or (brain.strip() and not _host_allowed(_host_of(brain)))):
        # 这家公司的明言大脑服务器地址（2026-11-15，`bll/brain/settings.company_brain_url`）：令牌要发过去，同一份白名单
        return None, ("下发的账号配置把明言大脑服务器（brain_base_url）指到了不在授权名单里的地址"
                      f"（{_host_of(str(brain)) or '未提供'}），已整份拒收。")
    for key, upper, what in (("cache_ttl_s", _MAX_CACHE_TTL_S, "离线沿用时长"),
                             ("timeout_s", _MAX_TIMEOUT_S, "登录超时")):
        why = _clamp(cfg, key, upper, what)
        if why:
            return None, why
    return cfg, ""


#: 这份配置在服务器上的位置（`/erpf-private/auth.yaml`）只写在 `provision._BUNDLE` 里：取它的
#: **唯一**一条路是 `provision.login_and_provision` 与 `refresh_provision`（`_BUNDLE` 里第一项）。
#: 原先这里另有一个 `_FETCH_PATH` 常量，2026-10-04 随单份取配置的老路一起删（只剩改名测试在读它）。
#:
#: **别再加一个 `connect_account_service` 这样的单份取配置函数**：那种「单份重取」的
#: 通道不验「下发的密钥能不能验过这个账号的令牌」、也不验公司对不对得上，而这两道闸门正是这份
#: 配置存在的理由。2026-09-13 真加过一个，从落地到删除**全程零调用**——同 `blobs.upload_pending`
#: 那次的教训：写好了没人调，等于这个功能不存在，却让人以为有这条路。
#: 同一天删掉的还有本模块的 `status_text()`：也是零调用，而设置页显示的是它自己的 `_account_rows`
#: （我甚至在那个没人看的函数上「修」过一次文案）。它要显示的「这台机器配的是哪家公司」确实该有，
#: 已经挪进设置页「账号与权限」面板的「所属公司」一行。
