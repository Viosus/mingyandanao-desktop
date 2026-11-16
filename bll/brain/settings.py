# -*- coding: utf-8 -*-
"""明言大脑接口的参数：`config/brain.yaml` 读出来、校验过、坏值退回缺省（2026-09-25 改版 P8a）。

为什么代码里要再存一份缺省（`_DEFAULTS`）
----------------------------------------
本仓踩过七次同一个坑：`bll/config` 读到**第一份存在的文件就整份返回、不与模板合并**，
而装机那天铺出来的配置之后覆盖安装原样保留——于是新版里新增的段，在升级上来的机器上一行都读不到。
所以这里的每一项都有代码缺省，**逐项等于 `config/brain.example.yaml`**（测试锁着两边相等），
配置缺段、缺键、写坏了都照缺省走，页面不会因为一份旧配置就打不开。

坏值怎么算
----------
类型不对、非正数、NaN、无穷大、布尔冒充整数（YAML 的 `true` 在 Python 里是 int 的子类）——
一律退回缺省，并在 stderr 记一行说清是哪一格、写的是什么。**不抛**：参数写坏不该让整页起不来。
少数项另有下限（`_LOWER`，目前只有 `timeout.rerun_s`，见文末），低于下限同样退回缺省并记一行。
`base_url` 允许写成空串（= 故意没配，客户端会说「还没有配置明言大脑服务器地址」），
但写成别的类型（列表、数字、`null`）按坏值处理。

**每一个数字项都有上限**（`_UPPER`，2026-09-25 复核 R1#8 + R3#4）：超了同样退回缺省并记一行。
两个来由：① 服务器自己有上限（会话记录一页最多 500 条、「上次这家」最多回看 20 场，超了回 400），
配大了等于每次都取不回来；② 毫秒 / 秒类的项最后要交给 `QTimer`，乘出来的毫秒数超过 2³¹-1
PySide 当场抛 OverflowError——实测配一个 `search_debounce_ms: 3000000000`，客户页与挑客户的小窗
直接建不起来、整个程序起不来。所以秒类的上限同时保证「× 1000 之后仍在 32 位整数里」。

枚举清单只管界面摆哪几颗选项；服务器给回来的、清单里没有的值，页面照样保住（见 drafts.py）。

上传录音与重新生成复盘（2026-09-27 第二轮 S7 / P8b）
--------------------------------------------------
- `timeout.upload_s`（缺省 600，上限 3600）：上传录音时**两段发送之间**最多等几秒——不是整次上传的
  总时长，慢网上传一个大文件照样传得完；
- `timeout.rerun_s`（缺省 180，下限 120，上限 280）：「重新生成复盘」是服务器在请求里同步跑九次上下的
  模型调用，这是等它回话的上限（同手机端的 3 分钟）；超了页面说「不确定」并重读，不说失败。
  **上限必须低于服务器前面那层 nginx 的 `proxy_read_timeout 300s`**（`server/deploy/nginx_sales.conf`
  的 `location /sales/`；2026-09-27 第二轮 S7 复核 #25 / #26）：原先许配到 600，配过 300 时
  等不到自己超时，先收到 nginx 的 504——那是「状态码 504，请稍后重试」，一句假的失败外加一个重试的邀请，
  而服务器那边照样跑完、照样写库。留 20 秒余量，让客户端自己的超时总在 nginx 之前到。
  **下限 120**（`_LOWER`，2026-09-27 第二轮 S7 复核二 #128）：正常跑一趟就要一两分钟，原先 0.5 秒都收，
  管理员为了「界面快一点」配成 30、60，每一次重新生成都等不到回话、全成了「不确定」；当时页面按住那颗键的
  时长也跟着这一格走，按住的时间过了服务器那一趟还在跑，一点就又起一趟。低于下限同上限一样退回缺省并记一行，
  恰好 120 放行。页面那一侧按住那颗键另有自己的下限（会话记录页的 `RERUN_HOLD_MIN_S`，360 秒，同一条 #128），
  这一格调短了按住也不跟着缩。
- `upload.max_bytes`（缺省 200000000，**上限也是它**，只能往小配）：单个录音文件多大，按字节、**十进制**
  ——服务器 `asr.max_upload_bytes` 的缺省正好是这个数，配大了服务器照样回 400，等于白传一趟。

客户双端同步（2026-10-03，`bll/brain/sync_customers.py`）
------------------------------------------------------
`customer_sync` 段：两边没对上的客户里，哪些摆出来问人「是不是同一家」——名字核心（去掉开头的地名、
结尾的「有限公司」这类字样）逐字相似到 `similar_ratio`（0～1，上限 1）、或一个包含另一个（核心至少
`min_core_chars` 个字），一家最多摆 `max_candidates` 对；`junk_words` 里的词出现在名字里的缺省不勾。
**只决定摆不摆出来、缺省勾不勾，不决定合不合**——合不合永远由人认（用户 2026-10-03 拍板）。
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from typing import Any, Optional, Tuple

#: 代码层缺省。**逐项等于 config/brain.example.yaml**（tests/test_brain_config.py 锁定）。
_DEFAULTS: dict = {
    "base_url": "https://106.15.230.133/sales",
    "timeout": {"connect_s": 5, "read_s": 20, "upload_s": 600, "rerun_s": 180},
    "customers": {
        "page_size": 50,
        "search_debounce_ms": 400,
        "timeline_limit": 20,
        "recap_meetings": None,
        "created_slack_s": 600,
        "company_types": ["工程公司", "门窗厂", "装饰公司", "散客", "其他"],
        "enterprise_natures": ["国企", "民企", "外资", "个体", "其他"],
        "contact_roles": ["决策者", "影响者", "技术负责人", "采购负责人", "使用者", "其他"],
    },
    "meetings": {
        "page_size": 50,
        "poll_interval_s": 8,
        "poll_max_minutes": 30,
        "audio_cache_max_mb": 1024,
        "attachment_cache_max_mb": 256,
        "visit_purposes": ["初次拜访", "需求洽谈", "报价跟进", "签约交付", "售后回访", "关系维护"],
        "conversation_kinds": ["business", "social", "mixed"],
    },
    # 待办（2026-11-05 改：三端互通，一次 `GET /api/todos` 取全部）：隔几分钟再去服务器对一次、做完的取最近几条
    "todos": {"sync_minutes": 2, "done_limit": 50},
    # 从电脑上传录音（2026-09-27 S7）：单个文件上限，字节、十进制（= 服务器 asr.max_upload_bytes 缺省）
    "upload": {"max_bytes": 200000000},
    # 客户双端同步（2026-10-03）：两边没对上的客户里，哪些摆出来问人「是不是同一家」、哪些缺省不勾
    "customer_sync": {
        "similar_ratio": 0.85,
        "min_core_chars": 2,
        "max_candidates": 5,
        "legal_words": ["股份有限公司", "有限责任公司", "有限公司", "集团公司", "集团", "分公司", "总公司",
                        "公司", "厂"],
        "region_words": ["北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江", "江苏",
                         "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南", "广东", "海南",
                         "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾", "内蒙古", "广西", "西藏",
                         "宁夏", "新疆", "香港", "澳门"],
        "junk_words": ["测试", "样品", "备片", "样例", "示例", "test"],
    },
}


#: 服务器会话记录列表一次最多给几条：`routers/meetings.py::list_meetings` 写死 `1 <= limit <= 500`，
#: 超了回 400「limit 须为 1 到 500 之间的整数」（2026-09-25 复核 C1/C20 对着服务器代码核过）。
#: **这是服务器的事实，不是可调参数**（同 `FACTORY_OFFSET_HOURS` 那条），所以不进 yaml。
#: 唯一真值在这里；`bll.brain.client.MEETINGS_LIMIT_MAX` 是同一个对象，页面从 client 那边取。
MEETINGS_LIMIT_MAX = 500

#: 团队共享（服务器叫 archive）列表一次最多给几条：`routers/archive.py::_LIMIT_MAX` 写死 200，
#: 超了回 400「limit 须为 1 到 200 之间的整数」——与会话记录的 500 **不是一个数**，
#: `meetings.page_size` 配到 500 时照搬过去每次都取不回来。同上是服务器的事实，不进 yaml；
#: `bll.brain.client.ARCHIVE_LIMIT_MAX` 是同一个对象（2026-09-27 S7）。
ARCHIVE_LIMIT_MAX = 200

#: 数字项的上限（含）。服务器那边的：`routers/meetings.py` 列表 limit 1～500，
#: `routers/customers.py` 的 `recap_meetings_max` 缺省 20（客户列表服务器没设顶，按会话记录的 500 收）；
#: 其余是「再大就没意义、而且乘成毫秒会溢出」的合理上限。
_UPPER: dict = {
    ("timeout", "connect_s"): 60,
    ("timeout", "read_s"): 600,
    ("customers", "page_size"): MEETINGS_LIMIT_MAX,
    ("customers", "search_debounce_ms"): 5000,
    ("customers", "timeline_limit"): MEETINGS_LIMIT_MAX,
    ("customers", "recap_meetings"): 20,
    ("customers", "created_slack_s"): 24 * 3600,
    ("meetings", "page_size"): MEETINGS_LIMIT_MAX,
    ("meetings", "poll_interval_s"): 600,
    ("meetings", "poll_max_minutes"): 24 * 60,
    ("meetings", "audio_cache_max_mb"): 100 * 1024,
    ("meetings", "attachment_cache_max_mb"): 100 * 1024,
    # 待办：隔多久对一次最多一天；做完的那一组一次最多取服务器一页（200 条）
    ("todos", "sync_minutes"): 24 * 60,
    ("todos", "done_limit"): 200,
    # 上传两段发送之间最多等一小时；重新生成最多等 280 秒：nginx 在 300 秒就掐了（回 504），
    # 客户端自己的超时要先到，页面才说得出「不确定、去重读」，而不是一句假的「出错了请重试」
    ("timeout", "upload_s"): 3600,
    ("timeout", "rerun_s"): 280,
    # 服务器 routers/meetings.py::_DEFAULT_MAX_AUDIO_BYTES：只能往小配，配大了服务器照样 400
    ("upload", "max_bytes"): 200000000,
    # 客户双端同步：相似度是 0～1 的比值；名字核心再长也只要几个字就够认；一家最多问几对
    ("customer_sync", "similar_ratio"): 1,
    ("customer_sync", "min_core_chars"): 10,
    ("customer_sync", "max_candidates"): 50,
}

#: 数字项的下限（含：正好等于下限的收）。只有「配小了整个功能就失灵」的项才有：
#: 重新生成复盘正常跑一趟要一两分钟，等不满这么久，每一次都成了「不确定」（第二轮 S7 复核二 #128）
_LOWER: dict = {
    ("timeout", "rerun_s"): 120,
}


@dataclass(frozen=True)
class BrainSettings:
    """校验过的参数。字段名与 yaml 的对应关系见 `load_settings`。"""

    base_url: str
    connect_s: float
    read_s: float
    #: 上传录音时两段发送之间最多等几秒（不是整次上传的总时长；2026-09-27 S7）
    upload_s: float
    #: 「重新生成复盘」服务器同步跑模型，最多等几秒（超了页面说「不确定」并重读；120～280，见文件头）
    rerun_s: float
    customer_page_size: int
    search_debounce_ms: int
    timeline_limit: int
    #: None = 不传，用服务器的缺省
    recap_meetings: Optional[int]
    #: 新建超时后「刷新列表」认「刚才建的」时，服务器建档时间最多比点保存那一刻早几秒还算
    #: （两台机器的钟对不齐的余量；客户页 C10，2026-09-25 第二轮复核）
    created_slack_s: int
    company_types: Tuple[str, ...]
    enterprise_natures: Tuple[str, ...]
    contact_roles: Tuple[str, ...]
    meeting_page_size: int
    poll_interval_s: float
    poll_max_minutes: float
    audio_cache_max_mb: int
    attachment_cache_max_mb: int
    visit_purposes: Tuple[str, ...]
    conversation_kinds: Tuple[str, ...]
    #: 待办隔多少分钟才再去明言大脑服务器对一次（2026-11-05 三端互通：一次 `GET /api/todos` 就够，手机上记的几分钟内过来）
    todo_sync_minutes: float
    #: 做完的待办取最近几条（「待办」页「做完的」那一组）
    todo_done_limit: int
    #: 单个录音文件最多多少字节（十进制；上传前本机先比一次，零请求就拦下）
    upload_max_bytes: int
    #: 客户双端同步（2026-10-03）：两个名字核心逐字相似到多少（0～1）才拿来问「是不是同一家」
    sync_similar_ratio: float
    #: 去掉地名与「有限公司」这类字样后，剩下至少几个字才拿来比「一个包含另一个」
    sync_min_core_chars: int
    #: 一家客户最多摆几对「可能是同一家」
    sync_max_candidates: int
    #: 比名字之前从结尾去掉的字样
    sync_legal_words: Tuple[str, ...]
    #: 比名字之前从开头去掉的地名
    sync_region_words: Tuple[str, ...]
    #: 名字里带着这些词的客户缺省不勾（像测试数据）
    sync_junk_words: Tuple[str, ...]


def _log(msg: str) -> None:
    print(f"[brain.settings] {msg}", file=sys.stderr, flush=True)


def _section(cfg: dict, name: str) -> dict:
    """取一段；缺 = 空（逐项退缺省），写成别的类型 = 整段退缺省并记一行。"""
    raw = cfg.get(name)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _log(f"「{name}」这一段不是一组键值（写的是 {raw!r}），整段按缺省走")
        return {}
    return raw


def _too_big(value: float, key: str, where: str, default: Any) -> bool:
    """超过上限就记一行、返回 True（调用方退回缺省）。"""
    upper = _UPPER.get((where, key))
    if upper is None or value <= upper:
        return False
    _log(f"{where}.{key} 写的是 {value!r}，超过了上限 {upper}，按缺省 {default} 走")
    return True


def _too_small(value: float, key: str, where: str, default: Any) -> bool:
    """低于下限就记一行、返回 True（调用方退回缺省）。没有下限的项恒 False。"""
    lower = _LOWER.get((where, key))
    if lower is None or value >= lower:
        return False
    _log(f"{where}.{key} 写的是 {value!r}，低于下限 {lower}，按缺省 {default} 走")
    return True


def _pos_int(section: dict, key: str, default: int, where: str) -> int:
    if key not in section:
        return default
    v = section[key]
    ok = isinstance(v, int) and not isinstance(v, bool) and v > 0
    if not ok and isinstance(v, float) and not isinstance(v, bool) and math.isfinite(v) \
            and v > 0 and float(v).is_integer():
        v, ok = int(v), True
    if not ok:
        _log(f"{where}.{key} 写的是 {v!r}，不是一个正整数，按缺省 {default} 走")
        return default
    if _too_big(v, key, where, default) or _too_small(v, key, where, default):
        return default
    return int(v)


def _pos_num(section: dict, key: str, default: float, where: str) -> float:
    if key not in section:
        return float(default)
    v = section[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _log(f"{where}.{key} 写的是 {v!r}，不是一个数，按缺省 {default} 走")
        return float(default)
    try:
        f = float(v)
    except OverflowError:            # 超大的整数转不成浮点数
        f = math.inf
    if not math.isfinite(f) or f <= 0:
        _log(f"{where}.{key} 写的是 {v!r}，不是一个有限的正数，按缺省 {default} 走")
        return float(default)
    if _too_big(f, key, where, default) or _too_small(f, key, where, default):
        return float(default)
    return f


def _str_list(section: dict, key: str, default: list, where: str) -> Tuple[str, ...]:
    if key not in section:
        return tuple(default)
    v = section[key]
    if not isinstance(v, list) or not v:
        _log(f"{where}.{key} 写的是 {v!r}，不是一份非空清单，按缺省走")
        return tuple(default)
    out = []
    for item in v:
        if not isinstance(item, str) or not item.strip():
            _log(f"{where}.{key} 里有一项 {item!r} 不是一个词，整份按缺省走")
            return tuple(default)
        text = item.strip()
        if text not in out:
            out.append(text)
    return tuple(out)


def _base_url(cfg: dict) -> str:
    if "base_url" not in cfg:
        return str(_DEFAULTS["base_url"])
    v = cfg["base_url"]
    if not isinstance(v, str):
        _log(f"base_url 写的是 {v!r}，不是一个地址，按缺省走")
        return str(_DEFAULTS["base_url"])
    # 老电脑装机那天抄下来的是 http://（2026-11-09 改走 https），照 auth_provision 那份名单换，不等人手改文件
    from bll.auth.auth_provision import secure_url

    return secure_url(v.strip().rstrip("/"))


def settings_from(cfg: Any) -> BrainSettings:
    """把一份（可能残缺、可能写坏的）配置字典变成校验过的参数。不抛。"""
    if not isinstance(cfg, dict):
        if cfg not in (None, {}):
            _log(f"brain.yaml 整份不是一组键值（写的是 {type(cfg).__name__}），全部按缺省走")
        cfg = {}
    d_to, d_cu, d_me = _DEFAULTS["timeout"], _DEFAULTS["customers"], _DEFAULTS["meetings"]
    d_td, d_up, d_cs = _DEFAULTS["todos"], _DEFAULTS["upload"], _DEFAULTS["customer_sync"]
    to = _section(cfg, "timeout")
    cu = _section(cfg, "customers")
    me = _section(cfg, "meetings")
    td = _section(cfg, "todos")
    up = _section(cfg, "upload")
    cs = _section(cfg, "customer_sync")
    return BrainSettings(
        base_url=_base_url(cfg),
        connect_s=_pos_num(to, "connect_s", d_to["connect_s"], "timeout"),
        read_s=_pos_num(to, "read_s", d_to["read_s"], "timeout"),
        upload_s=_pos_num(to, "upload_s", d_to["upload_s"], "timeout"),
        rerun_s=_pos_num(to, "rerun_s", d_to["rerun_s"], "timeout"),
        customer_page_size=_pos_int(cu, "page_size", d_cu["page_size"], "customers"),
        search_debounce_ms=_pos_int(cu, "search_debounce_ms", d_cu["search_debounce_ms"], "customers"),
        timeline_limit=_pos_int(cu, "timeline_limit", d_cu["timeline_limit"], "customers"),
        recap_meetings=_recap(cu),
        created_slack_s=_pos_int(cu, "created_slack_s", d_cu["created_slack_s"], "customers"),
        company_types=_str_list(cu, "company_types", d_cu["company_types"], "customers"),
        enterprise_natures=_str_list(cu, "enterprise_natures", d_cu["enterprise_natures"],
                                     "customers"),
        contact_roles=_str_list(cu, "contact_roles", d_cu["contact_roles"], "customers"),
        meeting_page_size=_pos_int(me, "page_size", d_me["page_size"], "meetings"),
        poll_interval_s=_pos_num(me, "poll_interval_s", d_me["poll_interval_s"], "meetings"),
        poll_max_minutes=_pos_num(me, "poll_max_minutes", d_me["poll_max_minutes"], "meetings"),
        audio_cache_max_mb=_pos_int(me, "audio_cache_max_mb", d_me["audio_cache_max_mb"],
                                    "meetings"),
        attachment_cache_max_mb=_pos_int(me, "attachment_cache_max_mb",
                                         d_me["attachment_cache_max_mb"], "meetings"),
        visit_purposes=_str_list(me, "visit_purposes", d_me["visit_purposes"], "meetings"),
        conversation_kinds=_str_list(me, "conversation_kinds", d_me["conversation_kinds"],
                                     "meetings"),
        todo_sync_minutes=_pos_num(td, "sync_minutes", d_td["sync_minutes"], "todos"),
        todo_done_limit=_pos_int(td, "done_limit", d_td["done_limit"], "todos"),
        upload_max_bytes=_pos_int(up, "max_bytes", d_up["max_bytes"], "upload"),
        sync_similar_ratio=_pos_num(cs, "similar_ratio", d_cs["similar_ratio"], "customer_sync"),
        sync_min_core_chars=_pos_int(cs, "min_core_chars", d_cs["min_core_chars"], "customer_sync"),
        sync_max_candidates=_pos_int(cs, "max_candidates", d_cs["max_candidates"], "customer_sync"),
        sync_legal_words=_str_list(cs, "legal_words", d_cs["legal_words"], "customer_sync"),
        sync_region_words=_str_list(cs, "region_words", d_cs["region_words"], "customer_sync"),
        sync_junk_words=_str_list(cs, "junk_words", d_cs["junk_words"], "customer_sync"),
    )


def _recap(section: dict) -> Optional[int]:
    """`recap_meetings`：null / 不写 = 用服务器缺省；写了就得是正整数，否则退回 null 并记一行。"""
    if "recap_meetings" not in section or section["recap_meetings"] is None:
        return _DEFAULTS["customers"]["recap_meetings"]
    v = section["recap_meetings"]
    if isinstance(v, int) and not isinstance(v, bool) and v > 0:
        if _too_big(v, "recap_meetings", "customers", "null（用服务器的）"):
            return _DEFAULTS["customers"]["recap_meetings"]
        return int(v)
    _log(f"customers.recap_meetings 写的是 {v!r}，不是一个正整数，按缺省（用服务器的）走")
    return _DEFAULTS["customers"]["recap_meetings"]


def load_settings() -> BrainSettings:
    """每次现读（改完配置即生效）。读不出来也不抛：全部按缺省走。"""
    try:
        from bll.config import load_brain_config

        cfg = load_brain_config()
    except Exception as exc:  # noqa: BLE001 - 配置模块自己出错也不该让页面起不来
        _log(f"读 brain.yaml 出错（{exc!r}），全部按缺省走")
        cfg = {}
    company_url = company_brain_url()
    if company_url:
        cfg = {**(cfg if isinstance(cfg, dict) else {}), "base_url": company_url}
    return settings_from(cfg)


def company_brain_url() -> str:
    """这家公司的明言大脑服务器地址：按公司下发的 auth.yaml 里那一格 `brain_base_url`（2026-11-15）。没写就是空串。

    用户：「ai规则也是必须分家的，后续会有别的公司加入明言大脑」；手机销售仓 11-14 的通报：明之言的客户 / 会话记录 /
    待办在 `/sales-mzy` 那个实例上，而 `brain.yaml` 是装机那天铺的、一台电脑一个地址——同一台电脑换了公司登录，
    原先照旧连上一家的实例（账号只进自己那一家，回 403）。auth.yaml 登录时最先按公司换掉，这一格跟着它走，
    写了就压过 `brain.yaml`；不在授权名单里的主机不认（令牌只发给白名单主机，`auth_provision.base_url_allowed`）。"""
    try:
        from bll.auth import service
        from bll.auth.auth_provision import base_url_allowed, secure_url

        cfg = service.load_auth_config()
        if not cfg.get("enabled"):
            return ""
        url = cfg.get("brain_base_url")
        if not isinstance(url, str) or not url.strip():
            return ""
        url = secure_url(url.strip().rstrip("/"))
        if not base_url_allowed(url):
            _log(f"auth.yaml 的 brain_base_url 指向授权名单外的主机（{url!r}），不用")
            return ""
        return url
    except Exception as exc:  # noqa: BLE001 - 读不出就照 brain.yaml
        _log(f"读 auth.yaml 的 brain_base_url 出错（{exc!r}），照 brain.yaml 走")
        return ""


def defaults() -> BrainSettings:
    """纯缺省（测试与自检用，不读任何文件）。"""
    return settings_from({})
