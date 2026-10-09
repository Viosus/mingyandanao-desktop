# -*- coding: utf-8 -*-
"""客户双端同步：明言大脑服务器（手机端）⇄ 本机 `customers` 表（电脑端）。

来历
----
- 2026-09-25 用户拍板「客户列表从明言大脑同步进本机表」，09-27 落地单向：服务器 → 本机，按名对上、
  只补空格、本机改过的不覆盖（合同的甲方落款、报价、AI 的 `get_customer_info` 用的都是本机表）。
- **2026-10-03 改双向**。用户：「你可以把所有客户的信息双端同步了」。追问之后拍板四条：
  ① 两边名字不完全一样、可能是同一家的（原话「电脑端和手机端里面可能有些重复的客户但是名字并不是
     百分百相同」）——**由人认**：程序只把「像」的一对对摆出来，不按名字自动合，也不各往对面建一份；
  ② 两边都填了、但填的不一样的格子——「都不动，列出来让人定」；
  ③ 点一下才同步，不自动跑；
  ④ 用管理员账号来点：管理员看得到全公司的客户，才认得出重复（销售只看得到自己名下的，
     拿销售账号把电脑端独有的往手机端建，建出来的多半是别的销售名下早有的客户）。
- 同日提交前对抗式复核（一个代理拿假服务器 + 临时库逐条实跑）逮到二十条，都改了，标「复核」的就是；
  改完同一个代理再跑一遍，又逮到六条（标「第二轮复核」），也改了。

怎么跑：先算清单，人看过点了才写
------------------------------
1. `read_snapshot`：服务器上的客户整份翻回来 + 本机表整份读进来，**一个字不写**（`/api/me` 问一次
   这个账号是谁、是不是管理员）。
2. `build_plan`：纯函数，算一张清单（`SyncPlan`）。界面上人每认定一对，就拿同一份快照重算一遍
   （不联网；「像不像」的比较结果记在快照上，重算不重比）。清单分五块：
   - **对上的**（`pairs`）：按 上次同步记下的对应关系（本机行 `profile_json.brain_id`）→ 同名 → ERP 编号 →
     名字键（全半角、大小写不分）依次对，最后是这一次人认定的；对上的这一对逐格比（见「逐格怎么比」）。
   - **可能是同一家**（`candidates`）：税号相同 / 电话相同 / ERP 编号相同 / 去掉地名与「有限公司」这类字样后同名 /
     一个名字包含另一个 / 名字很像 / 简称对得上——有一条就摆出来问人。**没对上的那一家拿去和另一边的每一家比，
     不只和另一边没对上的比**（复核：手机端新冒出来一家「冠鲁百川」，税号电话都和电脑端早已对上的那一行一样，
     原先根本不问、直接建到电脑端）。三种：两家都没对上（认「是」= 对上）；电脑端这家没对上、手机端那家已经对上了
     别的行（认「是」= 电脑端这一行是重复的那一份，不建到手机端，记 `brain_same_as`）；反过来（认「是」= 手机端那家
     是重复的，不建到电脑端，记在已对上的那一行的 `brain_also`）。人说「不是」的记在本机那一行（`brain_not_same`），
     下次不再问。**没定的那几家两边都不动**：不建到对面，下次接着问。
   - **只在手机端的**（`server_only`）：建到电脑端，缺省勾上。
   - **只在电脑端的**（`local_only`）：建到手机端、归在跑同步的这个账号名下，缺省勾上；**只有管理员能建**。
     人看过清单、没勾的记下来（`brain_push_skip`），下次缺省不勾；没弹清单的那一趟不记（复核：没人看过的不算人没勾）。
   - 名字里没有一个汉字、或带着 `junk_words` 里的词（「测试」「样品」「备片」……）的，缺省不勾，人能勾回来。
3. `apply_plan`：先问一次 `/api/me`——跑写这一段的账号和读清单时不是同一个，整份作废、一个字不写（复核：读的时候
   换了账号，原先照旧拿上一个账号的「是不是管理员」去建）。然后照人勾过、选过的写。**写之前每一格都再核一次**：
   本机那一行重读、手机端那一家重取，这一格要还是清单上看到的那个值才写（姓名与电话一起核，有一样变了两样都不写），
   这期间被人改过的不动、在结果里报数。往手机端建之前把服务器整份再翻一次，同名的已经有了就直接对上、不再建。

逐格怎么比（对上的一对，本机那一格 L、手机端那一格 S、上次同步时两边一致的值 b）
------------------------------------------------------------------------------
- L 与 S 一样：不动（电话按数字比，税号不分大小写）。
- **一边是镜像、没人碰过**：本机这一行是同步建出来的而且自那次同步起没人改过（`updated_at` 仍等于
  `brain_synced_at`、每一格都还是 b），这一行整行跟手机端走（手机端清空的这边也清空）——09-27 单向时就拍过的口径。
  反过来，手机端那一家是我们从电脑端建过去的（`sync_origin = local`）而且自那次起手机端没人改过（服务器
  `updated_at` 仍等于记下的那个、每一格都还是 b），手机端跟电脑端走。这两种在清单上摆在「补格子」里，人能去掉勾。
  **对上的行换了一家（重新对上）时，来历整份重记**（复核：留着上一家的 `sync_origin`，下一趟就把新对上的
  那一家当成我们推过去的镜像，电脑端一改就推过去）。
- 一边空、一边有：补到空的那一边——**除非上次同步时这一格两边都有值**（b 不空）：那是同步之后被人清掉的，
  另一边这期间改没改都不回填（复核：另一边也改过时原先当「补空格」回填了），摆进「两边不一样」。
- 两边都有、不一样：**都不动**，摆进「两边不一样」，旁边写上次同步时是什么（看得出是哪边改过），
  人可以逐格选「用电脑端的 / 用手机端的」，缺省「不动」。
- **联系人的姓名与电话是一件事**：姓名不一样时连电话一起算一格；电脑端有电话没姓名、而手机端那位的电话不一样时
  也算一格两边不一样（复核：原先把电脑端那个不知道是谁的电话和手机端那位的姓名拼成一个人）。
- **名称不比**：对上的一对名字本来就可能不一样（人认定的那种就是），两边各留各的，不改名也不列出来。
- 业务员（本机 `salesman` ← 服务器的归属人账号）只从手机端补到电脑端：归属人是权限，不从电脑端推过去。
- **两边都绝不删客户**。手机端删掉了的客户（管理员看全员，看不到就是删了），电脑端那一行留着，也不建回手机端；
  同名的另一家可以重新对上。**销售来跑时，看不到的那几家不当删了**（复核：原先说「手机端已经没有了」，还把
  电脑端那一行按名字改对上销售自己名下的一份，把八格推了进去）——那几行一个字不动，结果里如实说看不到。

手机端那一侧怎么写（`server_patch`，服务器契约见 `server/routers/customers.py`）
-------------------------------------------------------------------------
- 只发要改的那几个字段；开户银行与银行账号在服务器上是同一格 `bank_info`，整格替换——没改的那一半
  取写之前刚重取回来的那份，不拿清单上的旧值盖回去（同客户页 P8a 第二轮 C4 / C17）。
- 联系人是**全量清单**：服务器把清单里缺席的联系人删掉、没带的字段写成空。所以一律拿写之前刚重取回来
  的那份整份带上（每一位都经 `ContactDraft.to_payload` 带全字段与 id），只动主联系人：电话就改那一位的；
  **换了个人（姓名不一样）不改那一位的名字**——改了，挂在他名下的会话记录就成了另一个人的——同名的那位标成
  主联系人，没有同名的就加一位，原来那位留着、只是不再是主联系人；没有主联系人时同理。**换人时电脑端没写电话，
  就不动那一位原有的电话**（复核 HIGH：原先把手机端同名那位的电话写成了空）。换人时电话跟着一起带上
  （单发姓名会在手机端加出一位没有电话的主联系人）。服务器要求联系人有姓名：只有电话没有姓名的、
  要把联系人清空的，写不了，在结果里报数。
- ERP 编号写在服务器的「账期备注」里（`ERP编号 01862`，单向同步就按它读）：备注里已经写着编号就只换编号，
  没写就接在备注后面，原有的字一个不动。写回去再读出来不是原样的编号（带空格这类）不写，报数（复核）。
  ERP 编号在手机端已经属于另一家的不写；**销售来跑时一格 ERP 编号都不往手机端写**（他看不到别人名下的客户，查不了重）。
- 建到手机端：只带有值的那几格；不带归属人（服务器就归在跑同步的这个账号名下）。推的是清单上看到的那几格，
  这期间被人改过的那一格不推（复核：原先拿现读的那一份，人看到的和发出去的不是一回事）。

本机那一侧（沿用 09-27 的几条，别改松）
-------------------------------------
- 本机表整份读进来做索引，名字归一后比（`norm_name`，与 `store.customers.create_customer` 同口径）；
  **判「已经有同名的」一律用 `name_key`**（NFKC + 大小写折叠）：共库 `customers.name` 有唯一索引、排序规则
  全角半角大小写都不分，按 `norm_name` 判「没有」再插，共库照样回 1062（复核：「米兰之窗(北京)」与
  「米兰之窗（北京）」）；插的时候撞上唯一索引也只算「已经有了」，不让整趟写崩。
- 新建的行 `source = 'brain'`；来历记在 `profile_json`：`brain_id` / `brain_updated_at` / `brain_synced_at`
  （北京时间 `clock.now_str()`）/ `sync_base`（这一次两边一致的那几格）/ `sync_origin`（brain / local / none）。
  老的 `brain_fields`（单向时记的服务器值）读得懂——只拿来认「没人碰过的镜像」与「同步之后被人清掉的」，
  **不拿来说「上次同步时」**（那是当时的服务器值，电脑端那时可能留着自己的值），写的时候换成 `sync_base`。
- 改了格子的行 `updated_at` 与 `brain_synced_at` 写同一时刻；只改了来历的不动 `updated_at`（那是人改的时刻）。
- ERP 编号在本机属于另一行的不写（两行共一个编号，ERP 清单下次导入挂到谁头上说不清）——补格子、选边、
  整家新建三条路都查（复核：原先只有补格子查）。
- 值太长（共库上 `name` VARCHAR(200)、`customer_no` VARCHAR(32)，以 `db._MYSQL_COLUMN_TYPES` 为准）：
  名字太长这一家不建、别的格太长那一格不写（整家新建也一样），都报数——不截断，截断的编号就是另一个编号。
- **网络那一段不碰库，发请求之前先把本机已写的提交掉**（复核：原先 20 行一提交，中间夹着 GET / PATCH，
  SQLite 上别的连接这期间全是 database is locked，正是 09-27 修过的那个毛病换了个样子回来）。
  翻页中途停 = 一个都没写；写的中途停 = 已写的留着、结果里说清。本机库写到一半出错时抛 `SyncAborted`，
  里面带着已经做了的（含手机端那一半），调用方据此说清楚。
- 手机端那边出了连不上 / 超时 / 服务器出错这一类错，手机端剩下的活整个停下（不对着一台连不上的服务器
  一家一家地等超时），电脑端的照做；建客户时没拿到回应的报「不确定建上没有」——下次同步按名字就对上了，
  不会多建一家。

参数（相似度阈值、去掉的字样、地名、像测试数据的词）在 `config/brain.yaml` 的 `customer_sync` 段（铁律 4），
代码层有同样一份缺省（`bll/brain/settings._DEFAULTS`）。「像不像」两两比时先建索引（税号 / 电话 / 名字核心 /
子串 / 按长度分桶的相似度），一两千家乘几百家也只要一两秒，读的线程里算一次，之后清单重算都用记下的那份。
"""

from __future__ import annotations

import difflib
import json
import re
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

from bll import clock
from bll.brain.errors import BrainError
from bll.brain.models import Customer

#: 同步建出来的本机行的 `source` 值
SOURCE = "brain"

#: 服务器「账期备注」里写着的 ERP 客户编号：「ERP编号 01862」「ERP 编号：KH.001」都认（末尾的点、斜杠不算）
_ERP_NO_RE = re.compile(r"ERP\s*编号\s*[:：]?\s*([0-9A-Za-z][0-9A-Za-z\-_./]*)")
#: 「ERP编号 X」连同它前面的分隔符（从备注里清掉编号时用）
_ERP_SEG_RE = re.compile(r"\s*[，,；;。]?\s*ERP\s*编号\s*[:：]?\s*[0-9A-Za-z][0-9A-Za-z\-_./]*")
_ERP_TAIL = "._/-"

#: 映射到本机表的列（除 name 之外）
_COLUMNS = ("short_name", "tax_no", "bank", "bank_account", "address", "contact", "mobile",
            "customer_no", "salesman")
#: 能往手机端写的列（业务员 = 服务器的归属人账号，是权限，不从电脑端推过去）
_TWO_WAY = ("short_name", "tax_no", "bank", "bank_account", "address", "contact", "mobile",
            "customer_no")

#: 每一格的中文名（清单与结果里用）
COL_ZH = {"short_name": "简称", "tax_no": "税号", "bank": "开户银行", "bank_account": "银行账号",
          "address": "地址", "contact": "联系人", "mobile": "联系人电话", "customer_no": "ERP 编号",
          "salesman": "业务员"}

#: 读快照时一页取几家（服务器列表没设顶；页大一点，翻页期间排序变动的窗口就小一点）
_SNAPSHOT_PAGE = 200
#: 翻页最多翻多少页（服务器一直回同一页时不许转到天亮）
_MAX_PAGES = 2000
#: 写本机库时每写几行提交一次（发请求之前另外再提交一次，见文件头）
_COMMIT_EVERY = 20

#: 读两边的时候停下了
CANCELLED_BEFORE_WRITE = "中途停下了：还没开始写，一个都没写。"
#: 写的这一段跑起来时账号已经不是读清单时那个了
ACCOUNT_CHANGED = "跑同步的账号和读清单时不是同一个了，这一份清单作废，一个都没写。"
#: 什么都没写、两边也没有留着不一样的
ALL_SAME = "两边已经一样了。"
#: 什么都没写，但有没勾的、没认定的、两边不一样没动的（后面几句说清）
NOTHING_WRITTEN = "这一次没有写任何东西。"

#: 怎么对上的（清单上「对上的依据」那一列）
HOW_LINKED = "上次同步对上的"
HOW_DECIDED = "认定是同一家"
HOW_NAME = "同名"
HOW_ERP = "ERP 编号相同"

#: 冲突那一格人选了哪边
PICK_LOCAL = "local"
PICK_SERVER = "server"

#: `sync_origin`：本机行是同步建的 / 手机端那家是从电脑端推过去的 / 两边本来就各有
ORIGIN_BRAIN = "brain"
ORIGIN_LOCAL = "local"
ORIGIN_NONE = "none"

#: 「可能是同一家」的三种：两家都没对上 / 电脑端这家没对上、手机端那家已经对上了别的行 / 反过来
KIND_FREE = "free"
KIND_LOCAL_DUP = "local_dup"
KIND_SERVER_DUP = "server_dup"

#: 写不过去就停下手机端剩下的活的那几种错（连不上、超时、服务器出错、登录失效……）；
#: 别的（400 / 403 / 404 / 409：服务器不收这一家的改动）只跳过这一家
_FATAL_KINDS = ("timeout", "offline", "server", "expired", "no_session", "blocked", "bad_response",
                "not_configured", "bad_host")

_HAN_RE = re.compile(r"[一-鿿]")
_PAREN_RE = re.compile(r"\([^()]*\)")
_PUNCT_RE = re.compile(r"[\s\-_·•.,，。、;；:：'\"“”‘’【】\[\]{}<>《》/\\|]+")
#: 名字开头的「XX省 / XX市 / XX县 / XX区」（两到四个字再接行政区划字）
_ADMIN_RE = re.compile(r"^[一-鿿]{2,4}?(?:省|市|县|区|自治区|自治州|特别行政区)")


def _log(msg: str) -> None:
    print(f"[brain.sync_customers] {msg}", file=sys.stderr, flush=True)


# ════════════════════════════════════════════════════════════════════ 映射

def norm_name(name: Any) -> str:
    """客户名归一：去首尾空白、内部连续空白（含全角空格）收成一个（与 `store.customers.create_customer` 同口径）。"""
    return " ".join(str(name or "").split())


def name_key(name: Any) -> str:
    """认「同一个名字」用的键：NFKC（全半角归一）+ 大小写折叠 + 空白归一——与共库 `customers.name` 的唯一索引
    同一个口径（RDS 的 utf8mb4_0900_ai_ci 全角半角、大小写都不分；`bll/search/quick.py` 的 `_fold` 同理）。"""
    return " ".join(unicodedata.normalize("NFKC", str(name or "")).split()).casefold()


def erp_no_from_note(note: Any) -> str:
    """从账期备注里抠 ERP 客户编号；没写就是空串。"""
    m = _ERP_NO_RE.search(str(note or ""))
    return m.group(1).rstrip(_ERP_TAIL) if m else ""


def erp_round_trips(no: str) -> bool:
    """这个编号写进账期备注、再按 `erp_no_from_note` 读出来还是不是它（带空格这类的不是）。"""
    return bool(no) and erp_no_from_note(f"ERP编号 {no}") == no


def column_limits() -> Dict[str, int]:
    """共库上每一列的最大长度（`db._MYSQL_COLUMN_TYPES` 里 `customers.<列>` 的 VARCHAR 宽度）；
    没声明的列不限。SQLite 上本来不限，但同一份数据到了共库就会 1406——按共库的口径拦。"""
    try:
        from bll.store import db as _db

        types = getattr(_db, "_MYSQL_COLUMN_TYPES", {}) or {}
    except Exception:  # noqa: BLE001 - 读不到就不限
        return {}
    out: Dict[str, int] = {}
    for key, typ in types.items():
        if not str(key).startswith("customers."):
            continue
        m = re.search(r"VARCHAR\((\d+)\)", str(typ))
        if m:
            out[str(key).split(".", 1)[1]] = int(m.group(1))
    return out


def _clean_value(col: str, value: Any) -> str:
    text = str(value or "")
    return text.strip() if col == "address" else " ".join(text.split())


def map_fields(customer: Customer) -> Dict[str, str]:
    """一位明言大脑客户 → 本机表的列（含 `name`）。没给的值是空串。"""
    primary = customer.primary_contact
    out = {
        "name": norm_name(customer.name),
        "short_name": customer.short_name,
        "tax_no": customer.tax_no,
        "bank": customer.bank_name,
        "bank_account": customer.bank_account,
        "address": customer.address,
        "contact": primary.name if primary is not None else "",
        "mobile": primary.phone if primary is not None else "",
        "customer_no": erp_no_from_note(customer.credit_note),
        "salesman": customer.owner_username,
    }
    return {k: (v if k == "name" else _clean_value(k, v)) for k, v in out.items()}


def local_fields(row: Dict[str, Any]) -> Dict[str, str]:
    """本机一行 → 与 `map_fields` 同形（含 `name`）。"""
    out = {"name": norm_name(row.get("name"))}
    for col in _COLUMNS:
        out[col] = _clean_value(col, row.get(col))
    return out


def _digits(value: Any) -> str:
    from bll.brain.client import normalize_phone

    return normalize_phone(value)


def _tax(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).upper()


def same_value(col: str, a: str, b: str) -> bool:
    """两边这一格算不算一样：电话按数字比，税号不分大小写，其余逐字（空白已归一）。"""
    if a == b:
        return True
    if not a or not b:
        return False
    if col == "mobile":
        return _digits(a) == _digits(b) and bool(_digits(a))
    if col == "tax_no":
        return _tax(a) == _tax(b)
    return False


def _profile_of(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        return {}
    try:
        data = json.loads(row.get("profile_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _int_or_none(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _id_list(raw: Any) -> List[int]:
    out: List[int] = []
    if isinstance(raw, list):
        for v in raw:
            iv = _int_or_none(v)
            if iv is not None and iv not in out:
                out.append(iv)
    return out


def _base_of(profile: Dict[str, Any]) -> Tuple[Optional[Dict[str, str]], bool]:
    """(上次同步时两边一致的那几格, 是不是单向时期的老记录)。老记录 `brain_fields` 是当时的**服务器值**，
    电脑端那时可能留着自己的值——只拿它认「没人碰过的镜像」与「同步之后被人清掉的」，不拿来说「上次同步时」。"""
    base = profile.get("sync_base")
    if isinstance(base, dict):
        return {str(k): str(v or "") for k, v in base.items()}, False
    legacy = profile.get("brain_fields")
    if isinstance(legacy, dict):
        return {str(k): str(v or "") for k, v in legacy.items()}, True
    return None, False


# ════════════════════════════════════════════════════════════════════ 参数

@dataclass(frozen=True)
class MatchParams:
    """「可能是同一家」怎么认、什么样的名字缺省不勾（`config/brain.yaml` 的 `customer_sync` 段）。"""

    similar_ratio: float
    min_core_chars: int
    max_candidates: int
    legal_words: Tuple[str, ...]
    region_words: Tuple[str, ...]
    junk_words: Tuple[str, ...]


def load_params(settings: Any = None) -> MatchParams:
    """每次现读（铁律 4）。读不出来按代码缺省走（`settings.load_settings` 本身不抛）。"""
    if settings is None:
        from bll.brain.settings import load_settings

        settings = load_settings()
    return MatchParams(
        similar_ratio=float(settings.sync_similar_ratio),
        min_core_chars=int(settings.sync_min_core_chars),
        max_candidates=int(settings.sync_max_candidates),
        legal_words=tuple(settings.sync_legal_words),
        region_words=tuple(settings.sync_region_words),
        junk_words=tuple(settings.sync_junk_words),
    )


def core_name(name: Any, params: MatchParams) -> str:
    """认「是不是同一家」用的名字核心：全半角归一、去括号里的（多半是地名、分部）、去标点空白、
    去结尾的「有限公司 / 集团」这类字样、去开头的地名（省名清单 + 「XX市 / XX县 / XX区」）。"""
    s = unicodedata.normalize("NFKC", str(name or ""))
    s = _PAREN_RE.sub("", s)
    s = _PUNCT_RE.sub("", s).casefold()
    legal = sorted((w.casefold() for w in params.legal_words if w), key=len, reverse=True)
    regions = sorted((w.casefold() for w in params.region_words if w), key=len, reverse=True)
    for _round in range(4):
        before = s
        for w in legal:
            if s.endswith(w) and len(s) > len(w):
                s = s[: -len(w)]
                break
        m = _ADMIN_RE.match(s)
        if m and len(s) > m.end():
            s = s[m.end():]
        else:
            for w in regions:
                if s.startswith(w) and len(s) > len(w):
                    s = s[len(w):]
                    if s[:1] in ("省", "市") and len(s) > 1:
                        s = s[1:]
                    break
        if s == before:
            break
    return s


def looks_like_junk(name: str, params: MatchParams) -> bool:
    """像测试数据：名字里一个汉字都没有，或者带着 `junk_words` 里的词。只决定缺省勾不勾。"""
    if not _HAN_RE.search(name or ""):
        return True
    low = str(name or "").casefold()
    return any(w and w.casefold() in low for w in params.junk_words)


# ════════════════════════════════════════════════════════════════════ 快照

@dataclass
class Snapshot:
    """读回来的两边：服务器上的客户（这个账号看得到的）+ 本机表整份。界面重算清单就拿它。"""

    server: List[Customer]
    local: List[Dict[str, Any]]
    #: 跑同步的这个账号（服务器 `/api/me` 说的）
    runner: str = ""
    #: 服务器认它是管理员（看得到全公司的客户）
    admin: bool = False
    #: 「像不像」两两比过的结果（只记有证据的那几对），按参数记；同一份快照重算清单时不重比
    _cache: Dict[Any, Any] = field(default_factory=dict, repr=False)


def who_is_running(client: Any) -> Tuple[str, bool]:
    """服务器眼里跑同步的是谁、是不是管理员。老服务器没有 `/api/me` 时按「不是管理员」走（宁可少建）。"""
    fallback = str(getattr(client, "username", "") or "")
    me = getattr(client, "me", None)
    if not callable(me):
        return fallback, False
    try:
        info = me()
    except BrainError as err:
        if err.kind in ("not_found", "bad_response", "invalid"):
            _log(f"问不出这个账号是不是管理员（{err.kind}），按不是管理员走")
            return fallback, False
        raise
    return str(getattr(info, "username", "") or fallback), bool(getattr(info, "is_admin", False))


def fetch_all_customers(client: Any, *, cancel: Optional[Callable[[], bool]] = None,
                        progress: Optional[Callable[[int, int], None]] = None,
                        page_size: Optional[int] = None) -> List[Customer]:
    """把服务器上的客户整份翻回来（不碰库），按 id 去重（翻页期间排序变了会重一两家）。
    服务器给了总数就翻到总数为止（一页回得比要的少不算到头：前面有一层代理把 limit 压小了也不会少翻）。
    中途停下抛 `BrainError("cancelled")`；服务器出错原样抛。"""
    limit = int(page_size or _SNAPSHOT_PAGE)
    out: List[Customer] = []
    seen: Set[Any] = set()
    offset = 0
    total_hint: Optional[int] = None
    for _page_no in range(_MAX_PAGES):
        if cancel is not None and cancel():
            raise BrainError("cancelled", CANCELLED_BEFORE_WRITE)
        page = client.list_customers(limit=limit, offset=offset)
        items: List[Customer] = list(getattr(page, "items", None) or [])
        if getattr(page, "total", None) is not None:
            total_hint = int(page.total)
        for c in items:
            key = c.id if c.id is not None else id(c)
            if key not in seen:
                seen.add(key)
                out.append(c)
        offset += len(items)
        if progress is not None:
            progress(len(out), int(total_hint or 0))
        if not items:
            return out
        if total_hint is not None:
            if offset >= total_hint:
                return out
        elif len(items) < limit:
            return out
    _log(f"翻了 {_MAX_PAGES} 页还没到头（offset={offset}），停下；已翻到的照常用")
    return out


def read_snapshot(conn: Any, client: Any, *, cancel: Optional[Callable[[], bool]] = None,
                  progress: Optional[Callable[[int, int], None]] = None,
                  page_size: Optional[int] = None) -> Snapshot:
    """读两边，一个字不写。`progress(已读几家, 服务器说的总数)`。"""
    runner, admin = who_is_running(client)
    server = fetch_all_customers(client, cancel=cancel, progress=progress, page_size=page_size)
    local = [dict(r) for r in conn.execute("SELECT * FROM customers ORDER BY id").fetchall()]
    return Snapshot(server=server, local=local, runner=runner, admin=admin)


# ════════════════════════════════════════════════════════════════════ 清单

@dataclass
class Change:
    """要写的一格。`side`：local = 写到电脑端，server = 写到手机端。`kind`：fill 补空格 / follow 跟着改。"""

    key: str
    lid: int
    sid: int
    col: str
    side: str
    old: str
    new: str
    kind: str


@dataclass
class Conflict:
    """两边不一样、不动的一格（人可以选用哪边的）。联系人是一件事（姓名与电话一起）。"""

    key: str
    lid: int
    sid: int
    col: str
    local: str
    server: str
    #: 上次同步时两边一致的值；None = 不知道（第一次同步，或单向时期的老记录）
    base: Optional[str]
    #: 选了哪边时真正要写的格子
    local_cells: Dict[str, str] = field(default_factory=dict)
    server_cells: Dict[str, str] = field(default_factory=dict)

    def changed_side(self) -> str:
        """看得出是哪边改过：local / server / both / 空串（不知道）。"""
        if self.base is None:
            return ""
        lc = not same_value(self.col, self.local, self.base)
        sc = not same_value(self.col, self.server, self.base)
        if lc and not sc:
            return "local"
        if sc and not lc:
            return "server"
        return "both" if lc and sc else ""


@dataclass
class Pair:
    """对上的一对。"""

    lid: int
    sid: int
    how: str
    row: Dict[str, Any]
    customer: Customer
    lf: Dict[str, str]
    sf: Dict[str, str]
    changes: List[Change] = field(default_factory=list)
    conflicts: List[Conflict] = field(default_factory=list)
    #: brain = 本机这一行是同步建的；local = 手机端那一家是从电脑端建过去的；空 = 两边本来就各有
    origin: str = ""
    #: 本机这一行是没人碰过的镜像（整行跟手机端走）
    local_mirror: bool = False
    #: 手机端那一家是没人碰过的镜像（跟电脑端走）
    server_mirror: bool = False

    @property
    def name(self) -> str:
        return self.lf.get("name", "")

    @property
    def server_name(self) -> str:
        return self.sf.get("name", "")


@dataclass
class Candidate:
    """可能是同一家的一对：等人认。`kind` 见 `KIND_*`。"""

    lid: int
    sid: int
    row: Dict[str, Any]
    customer: Customer
    lf: Dict[str, str]
    sf: Dict[str, str]
    why: Tuple[str, ...]
    score: float
    kind: str = KIND_FREE

    @property
    def key(self) -> Tuple[int, int]:
        return (self.lid, self.sid)


@dataclass
class OneSide:
    """只在一边有的一家。`side`：server = 只在手机端（建到电脑端）；local = 只在电脑端（建到手机端）。
    `fields` 是要建过去的那几格（太长的、ERP 编号属于别家的已经空掉）；`orig` 是读的时候这一家原本的样子。"""

    key: str
    side: str
    ident: int
    name: str
    fields: Dict[str, str]
    row: Optional[Dict[str, Any]] = None
    customer: Optional[Customer] = None
    default_on: bool = True
    #: 建到手机端时归在谁名下（只在手机端的：它现在的归属）
    owner: str = ""
    #: 上次人没勾（下次缺省也不勾）
    skipped_before: bool = False
    orig: Dict[str, str] = field(default_factory=dict)


@dataclass
class SyncPlan:
    pairs: List[Pair]
    candidates: List[Candidate]
    server_only: List[OneSide]
    local_only: List[OneSide]
    runner: str = ""
    admin: bool = False
    server_total: int = 0
    local_total: int = 0
    #: 服务器上没有名称的客户（对不上，跳过）
    no_name: int = 0
    #: 名字超过共库那一列长度的（建不到电脑端）
    too_long: int = 0
    #: 手机端与别的客户同名的几家（电脑端那张表一个名字只能有一行，建不过去）
    same_name_server: int = 0
    #: 电脑端与手机端别的客户同名的几行（建过去就是手机端一个名字两家）
    same_name_local: int = 0
    #: 上次对上过、这一次手机端已经没有了（管理员看全员，看不到就是删了）的电脑端行：留着，不建回去
    linked_gone: int = 0
    #: 上次对上过、这个账号看不到的电脑端行（销售来跑时，别人名下的）：一个字不动
    unseen: int = 0
    #: ERP 编号在那一边属于另一家，没写的格数
    no_conflicts: int = 0
    #: ERP 编号写进备注再读出来不是原样，没写到手机端的格数
    erp_unpushable: int = 0
    #: 销售来跑时没往手机端写的 ERP 编号格数
    erp_admin_only: int = 0
    #: 销售来跑时，对上的那一家是别人名下的（2026-10-08 服务器放开同公司都看得见全部客户，改仍只认归属人）：
    #: 往手机端写的格子一格不排（排了服务器也 404），电脑端那一边照常补
    not_mine: int = 0
    #: 电脑端只有电话没有联系人姓名，电话写不到手机端的家数
    no_contact_name: int = 0
    #: 手机端那位同名联系人原有的电话与电脑端不一样，没动的处数
    phone_kept: int = 0
    #: 太长没写的格数，与举例
    trimmed: int = 0
    trimmed_examples: List[str] = field(default_factory=list)
    #: 「可能是同一家」还没定、两边都没动的行数
    held_local: int = 0
    held_server: int = 0
    #: 这份清单认的「不是同一家」（记下来的 + 这一次人说的）
    not_same: FrozenSet[Tuple[int, int]] = frozenset()
    #: 这一次人认定「是同一家」、而另一边那家已经对上了别的——要记下来的重复：本机 id → 手机端 id
    new_same_as: Dict[int, int] = field(default_factory=dict)
    #: 同上，手机端这家是重复的那一份：已对上的本机 id → [手机端 id]
    new_also: Dict[int, List[int]] = field(default_factory=dict)
    #: 读的时候手机端各家的 ERP 编号归谁（写之前查重用）
    server_erp: Dict[str, int] = field(default_factory=dict)

    def changes(self) -> List[Change]:
        return [c for p in self.pairs for c in p.changes]

    def conflicts(self) -> List[Conflict]:
        return [c for p in self.pairs for c in p.conflicts]

    def pair_of(self, lid: int, sid: int) -> Optional[Pair]:
        for p in self.pairs:
            if p.lid == lid and p.sid == sid:
                return p
        return None

    def has_work(self) -> bool:
        """有没有要人看的东西：要认的、要建的（缺省勾上的）、要补的、两边不一样的。"""
        if self.candidates or self.changes() or self.conflicts():
            return True
        if any(o.default_on for o in self.server_only):
            return True
        return self.admin and any(o.default_on for o in self.local_only)


def _pair_key(lid: int, sid: int, col: str, side: str = "") -> str:
    return f"{lid}:{sid}:{col}" + (f":{side}" if side else "")


def _local_mirror(row: Dict[str, Any], profile: Dict[str, Any], lf: Dict[str, str],
                  base: Optional[Dict[str, str]]) -> bool:
    """本机这一行是同步建的、而且自那次同步起没人改过：`updated_at` 仍等于 `brain_synced_at`，
    **并且**每一格都还是上次同步时的值。第二道是必须的：时间戳只到秒，同一秒里同步完、人又改了一格，
    只看时间戳会把人刚改的那一格当成「没人改过」盖掉（09-27 复核）。"""
    if str(row.get("source") or "") != SOURCE or base is None:
        return False
    synced = str(profile.get("brain_synced_at") or "")
    if not synced or str(row.get("updated_at") or "") != synced:
        return False
    return all(col in base and lf[col] == base[col] for col in _COLUMNS)


def _server_mirror(customer: Customer, profile: Dict[str, Any], sf: Dict[str, str],
                   base: Optional[Dict[str, str]]) -> bool:
    """手机端那一家是从电脑端建过去的、而且自那次起手机端没人改过（服务器改动时间没变、每一格都还是那时的值）。"""
    if base is None:
        return False
    stamp = str(profile.get("brain_updated_at") or "")
    if not stamp or str(customer.updated_at or "") != stamp:
        return False
    return all(col in base and sf[col] == base[col] for col in _TWO_WAY)


class _Owners:
    """ERP 编号归谁（两边各一份），补编号之前问一句「是不是属于另一家」。"""

    def __init__(self) -> None:
        self.local: Dict[str, int] = {}
        self.server: Dict[str, int] = {}

    def local_other(self, no: str, lid: int) -> bool:
        owner = self.local.get(no)
        return owner is not None and owner != lid

    def server_other(self, no: str, sid: int) -> bool:
        owner = self.server.get(no)
        return owner is not None and owner != sid


def _twin_phone(customer: Customer, name: str) -> str:
    """手机端那一家里与 `name` 同名的那位联系人原有的电话（没有这个人、或他没有电话都是空串）。"""
    for c in customer.contacts:
        if norm_name(c.name) == norm_name(name):
            return _clean_value("mobile", c.phone)
    return ""


def _contact_text(fields: Dict[str, str]) -> str:
    """联系人那一格摆给人看的样子：姓名，有电话就接在后面。"""
    name, phone = fields.get("contact", ""), fields.get("mobile", "")
    return f"{name}　{phone}" if name and phone else (name or phone)


def _merge(pair: Pair, base: Optional[Dict[str, str]], legacy: bool, owners: _Owners,
           limits: Dict[str, int], plan: SyncPlan, admin: bool) -> None:
    """对上的一对逐格比（口径见文件头「逐格怎么比」），结果写进 `pair.changes` / `pair.conflicts`。"""
    lf, sf, lid, sid = pair.lf, pair.sf, pair.lid, pair.sid
    shown = None if legacy else base

    def b_of(col: str) -> str:
        return base.get(col, "") if base is not None else ""

    def add_change(col: str, side: str, old: str, new: str, kind: str) -> None:
        owner = str(getattr(pair.customer, "owner_username", "") or "")
        if side == "server" and not admin and plan.runner and owner not in ("", plan.runner):
            plan.not_mine += 1                 # 看得见、改不了：别人名下的手机端客户（2026-10-08）
            return
        if col == "customer_no" and new:
            if side == "local":
                if owners.local_other(new, lid):
                    plan.no_conflicts += 1
                    return
            else:
                if not admin:
                    plan.erp_admin_only += 1
                    return
                if owners.server_other(new, sid):
                    plan.no_conflicts += 1
                    return
                if not erp_round_trips(new):
                    plan.erp_unpushable += 1
                    return
        if side == "local":
            cap = limits.get(col)
            if cap and len(new) > cap:
                plan.trimmed += 1
                if len(plan.trimmed_examples) < 3:
                    plan.trimmed_examples.append(f"{pair.name} 的{COL_ZH.get(col, col)}")
                return
        pair.changes.append(Change(key=_pair_key(lid, sid, col, side), lid=lid, sid=sid, col=col,
                                   side=side, old=old, new=new, kind=kind))

    def add_conflict(col: str) -> None:
        pair.conflicts.append(Conflict(
            key=_pair_key(lid, sid, col), lid=lid, sid=sid, col=col, local=lf[col], server=sf[col],
            base=(shown.get(col) if shown is not None and col in shown else None),
            local_cells={col: lf[col]}, server_cells={col: sf[col]}))

    def add_contact_conflict() -> None:
        shown_base = None
        if shown is not None and ("contact" in shown or "mobile" in shown):
            shown_base = _contact_text({"contact": shown.get("contact", ""), "mobile": shown.get("mobile", "")})
        pair.conflicts.append(Conflict(
            key=_pair_key(lid, sid, "contact"), lid=lid, sid=sid, col="contact",
            local=_contact_text(lf), server=_contact_text(sf), base=shown_base,
            local_cells={"contact": lf["contact"], "mobile": lf["mobile"]},
            server_cells={"contact": sf["contact"], "mobile": sf["mobile"]}))

    def cell(col: str) -> None:
        lv, sv = lf[col], sf[col]
        if same_value(col, lv, sv):
            return
        if col == "salesman":
            if not lv and sv and pair.origin != ORIGIN_LOCAL:
                add_change(col, "local", "", sv, "fill")
            return
        if not lv:
            if b_of(col):
                add_conflict(col)          # 上次同步时两边有值、现在电脑端空了：人清掉的，另一边改没改都不回填
            else:
                add_change(col, "local", "", sv, "fill")
        elif not sv:
            if b_of(col):
                add_conflict(col)          # 手机端那一格是同步之后被人清掉的
            else:
                add_change(col, "server", "", lv, "fill")
        else:
            add_conflict(col)

    if pair.local_mirror or pair.server_mirror:
        side = "local" if pair.local_mirror else "server"
        for col in (_COLUMNS if side == "local" else _TWO_WAY):
            if same_value(col, lf[col], sf[col]):
                continue
            if side == "local":
                add_change(col, "local", lf[col], sf[col], "follow")
            else:
                add_change(col, "server", sf[col], lf[col], "follow")
        return

    # ── 联系人：姓名与电话是一件事
    lc, lm, sc, sm = lf["contact"], lf["mobile"], sf["contact"], sf["mobile"]
    if lc and sc:
        if same_value("contact", lc, sc):
            cell("mobile")
        else:
            add_contact_conflict()
    elif sc:                                       # 电脑端没写联系人姓名
        if b_of("contact") or (lm and not same_value("mobile", lm, sm)):
            add_contact_conflict()                 # 人清掉的，或电脑端那个电话不知道是谁的
        else:
            add_change("contact", "local", "", sc, "fill")
            if not lm and sm:
                add_change("mobile", "local", "", sm, "fill")
    elif lc:                                       # 手机端没有主联系人（那就也没有电话）
        if b_of("contact"):
            add_contact_conflict()
        else:
            add_change("contact", "server", "", lc, "fill")
            if lm:
                # 手机端已经有一位同名联系人（只是没标成主联系人）：标他就行；他原有的电话不一样就不动
                # （第二轮复核 N4：原先清单上写「原来空」，写的时候却把他原有的电话换掉了）
                had = _twin_phone(pair.customer, lc)
                if not had:
                    add_change("mobile", "server", sm, lm, "fill")
                elif not same_value("mobile", lm, had):
                    plan.phone_kept += 1
    elif lm:
        plan.no_contact_name += 1                  # 两边都没有姓名、电脑端只有电话：手机端的联系人要有姓名
    for col in _COLUMNS:
        if col not in ("contact", "mobile"):
            cell(col)


# ────────────────────────────────────────────────────────────────── 像不像

def _phones_local(lf: Dict[str, str], row: Dict[str, Any]) -> Set[str]:
    out = set()
    for v in (lf.get("mobile"), row.get("phone")):
        d = _digits(v)
        if len(d) >= 7:
            out.add(d)
    return out


def _phones_server(customer: Customer) -> Set[str]:
    out = set()
    for c in customer.contacts:
        d = _digits(c.phone)
        if len(d) >= 7:
            out.add(d)
    return out


def _evidence(lf: Dict[str, str], row: Dict[str, Any], sf: Dict[str, str], customer: Customer,
              params: MatchParams, cores: Tuple[str, str],
              shorts: Optional[Tuple[str, str]] = None) -> Tuple[Tuple[str, ...], float]:
    """两家像不像同一家：有哪几条证据、分数（排序用）。一条都没有返回空。"""
    why: List[str] = []
    score = 0.0
    lt, st = _tax(lf["tax_no"]), _tax(sf["tax_no"])
    if len(lt) >= 8 and lt == st:
        why.append("税号相同")
        score += 3.0
    if _phones_local(lf, row) & _phones_server(customer):
        why.append("电话相同")
        score += 3.0
    if lf["customer_no"] and lf["customer_no"] == sf["customer_no"]:
        why.append("ERP 编号相同")
        score += 3.0
    lc, sc = cores
    minc = max(1, int(params.min_core_chars))
    if lc and sc:
        if lc == sc and len(lc) >= minc:
            why.append("去掉地名和公司字样后同名")
            score += 2.5
        elif min(len(lc), len(sc)) >= minc and (lc in sc or sc in lc):
            why.append("一个名字包含另一个")
            score += 2.0
        else:
            matcher = difflib.SequenceMatcher(None, lc, sc)
            if matcher.real_quick_ratio() >= params.similar_ratio and \
                    matcher.quick_ratio() >= params.similar_ratio:
                ratio = matcher.ratio()
                if ratio >= params.similar_ratio:
                    why.append("名字很像")
                    score += 2.0 * ratio
    if shorts is None:
        shorts = (core_name(lf["short_name"], params), core_name(sf["short_name"], params))
    l_short, s_short = shorts
    for short, other in ((s_short, lc), (l_short, sc)):
        if len(short) >= minc and other and short in other and "简称对得上" not in why:
            why.append("简称对得上")
            score += 1.5
    return tuple(why), score


def _substrings(text: str, minimum: int) -> Set[str]:
    out = set()
    n = len(text)
    for i in range(n):
        for j in range(i + max(1, minimum), n + 1):
            out.add(text[i:j])
    return out


def all_evidence(snap: Snapshot, params: MatchParams,
                 cancel: Optional[Callable[[], bool]] = None) -> Dict[Tuple[int, int], Tuple[Tuple[str, ...], float]]:
    """两边每一对里有证据的那几对 → (证据, 分数)。先用索引挑出可能有证据的对（税号、电话、核心名、子串、
    按长度分桶的相似度），再逐对按 `_evidence` 定——结果与两两全比逐对一样，只是快。按参数记在快照上。
    `cancel()` 每比完一家手机端客户问一次，停了抛 `BrainError("cancelled")`。"""
    key = ("evidence", params)
    cached = snap._cache.get(key)
    if cached is not None:
        return cached
    minc = max(1, int(params.min_core_chars))
    ratio_min = float(params.similar_ratio)
    locs: Dict[int, Tuple[Dict[str, Any], Dict[str, str], str, str]] = {}
    for row in snap.local:
        lid = _int_or_none(row.get("id"))
        if lid is None:
            continue
        lf = local_fields(row)
        if not lf["name"]:
            continue
        locs[lid] = (row, lf, core_name(lf["name"], params), core_name(lf["short_name"], params))
    srvs: Dict[int, Tuple[Customer, Dict[str, str], str, str]] = {}
    for c in snap.server:
        if c.id is None:
            continue
        sf = map_fields(c)
        if not sf["name"]:
            continue
        srvs[int(c.id)] = (c, sf, core_name(sf["name"], params), core_name(sf["short_name"], params))

    maybe: Set[Tuple[int, int]] = set()
    s_tax: Dict[str, List[int]] = defaultdict(list)
    s_erp: Dict[str, List[int]] = defaultdict(list)
    s_phone: Dict[str, List[int]] = defaultdict(list)
    s_core: Dict[str, List[int]] = defaultdict(list)
    s_short: Dict[str, List[int]] = defaultdict(list)
    s_sub: Dict[str, List[int]] = defaultdict(list)
    for sid, (c, sf, sc, ss) in srvs.items():
        t = _tax(sf["tax_no"])
        if len(t) >= 8:
            s_tax[t].append(sid)
        if sf["customer_no"]:
            s_erp[sf["customer_no"]].append(sid)
        for d in _phones_server(c):
            s_phone[d].append(sid)
        if sc:
            s_core[sc].append(sid)
            if len(sc) >= minc:
                for sub in _substrings(sc, minc):
                    s_sub[sub].append(sid)
        if len(ss) >= minc:
            s_short[ss].append(sid)
    for lid, (row, lf, lc, ls) in locs.items():
        t = _tax(lf["tax_no"])
        if len(t) >= 8:
            maybe.update((lid, sid) for sid in s_tax.get(t, ()))
        if lf["customer_no"]:
            maybe.update((lid, sid) for sid in s_erp.get(lf["customer_no"], ()))
        for d in _phones_local(lf, row):
            maybe.update((lid, sid) for sid in s_phone.get(d, ()))
        if lc:
            maybe.update((lid, sid) for sid in s_core.get(lc, ()))
            if len(lc) >= minc:
                maybe.update((lid, sid) for sid in s_sub.get(lc, ()))       # 电脑端的核心名在手机端的里面
                for sub in _substrings(lc, minc):                          # 手机端的核心名 / 简称在电脑端的里面
                    maybe.update((lid, sid) for sid in s_core.get(sub, ()))
                    maybe.update((lid, sid) for sid in s_short.get(sub, ()))
        if len(ls) >= minc:
            maybe.update((lid, sid) for sid in s_sub.get(ls, ()))           # 电脑端的简称在手机端的核心名里面
    # 名字很像：按长度分桶，长度差得太远的 real_quick_ratio 就过不了，不必比
    by_len: Dict[int, List[Tuple[int, str]]] = defaultdict(list)
    for lid, (_row, _lf, lc, _ls) in locs.items():
        if lc:
            by_len[len(lc)].append((lid, lc))
    matcher = difflib.SequenceMatcher(None)
    for sid, (_c, _sf, sc, _ss) in srvs.items():
        if cancel is not None and cancel():
            raise BrainError("cancelled", CANCELLED_BEFORE_WRITE)
        if not sc:
            continue
        matcher.set_seq2(sc)
        lb = len(sc)
        for la, bucket in by_len.items():
            if 2.0 * min(la, lb) / (la + lb) < ratio_min:
                continue                               # 长度差这么多，real_quick_ratio 就过不了
            for lid, lc in bucket:
                if (lid, sid) in maybe:
                    continue
                matcher.set_seq1(lc)
                if matcher.real_quick_ratio() >= ratio_min and matcher.quick_ratio() >= ratio_min \
                        and matcher.ratio() >= ratio_min:
                    maybe.add((lid, sid))
    out: Dict[Tuple[int, int], Tuple[Tuple[str, ...], float]] = {}
    for lid, sid in maybe:
        row, lf, lc, ls = locs[lid]
        c, sf, sc, ss = srvs[sid]
        why, score = _evidence(lf, row, sf, c, params, (lc, sc), (ls, ss))
        if why:
            out[(lid, sid)] = (why, score)
    snap._cache[key] = out
    return out


# ────────────────────────────────────────────────────────────────── 算清单

def build_plan(snap: Snapshot, *, same: Iterable[Tuple[int, int]] = (),
               not_same: Iterable[Tuple[int, int]] = (), params: Optional[MatchParams] = None,
               limits: Optional[Dict[str, int]] = None,
               cancel: Optional[Callable[[], bool]] = None) -> SyncPlan:
    """算清单（纯函数，不联网不写库）。`same` / `not_same`：这一次人在清单上认定的（本机 id, 服务器 id）；
    记下来的决定从本机行的 `profile_json` 里读。`cancel()` 在两两比的时候问。"""
    params = params or load_params()
    limits = column_limits() if limits is None else limits
    plan = SyncPlan(pairs=[], candidates=[], server_only=[], local_only=[], runner=snap.runner,
                    admin=snap.admin)
    admin = snap.admin

    # ── 两边
    servers: List[Tuple[int, Customer, Dict[str, str]]] = []
    for c in snap.server:
        if c.id is None:
            continue
        f = map_fields(c)
        if not f["name"]:
            plan.no_name += 1
            continue
        servers.append((int(c.id), c, f))
    plan.server_total = len(servers)
    by_sid = {sid: (c, f) for sid, c, f in servers}
    locals_: List[Tuple[int, Dict[str, Any], Dict[str, str], Dict[str, Any]]] = []
    for row in snap.local:
        lid = _int_or_none(row.get("id"))
        if lid is None:
            continue
        locals_.append((lid, row, local_fields(row), _profile_of(row)))
    plan.local_total = len(locals_)
    by_lid = {lid: (row, lf, prof) for lid, row, lf, prof in locals_}

    # ── 人的决定（记下来的 + 这一次的）
    remembered: Set[Tuple[int, int]] = set()
    for lid, _row, _lf, prof in locals_:
        for sid in _id_list(prof.get("brain_not_same")):
            remembered.add((lid, sid))
    decided_list: List[Tuple[int, int]] = []           # 按人认定的先后（第二轮复核 N6：原先按编号排，与清单上看到的反了）
    for a, b in same:
        key = (int(a), int(b))
        if key not in decided_list:
            decided_list.append(key)
    decided_same = set(decided_list)
    no_pairs = (remembered | {(int(a), int(b)) for a, b in not_same}) - decided_same
    plan.not_same = frozenset(no_pairs)

    owners = _Owners()
    for lid, _row, lf, _p in locals_:
        if lf["customer_no"]:
            owners.local.setdefault(lf["customer_no"], lid)
    for sid, _c, f in servers:
        if f["customer_no"]:
            owners.server.setdefault(f["customer_no"], sid)
    plan.server_erp = dict(owners.server)

    taken_l: Set[int] = set()
    taken_s: Set[int] = set()
    gone: Set[int] = set()
    unseen: Set[int] = set()
    dup_local: Dict[int, int] = {}
    dup_server: Dict[int, int] = {}

    def link(lid: int, sid: int, how: str) -> None:
        taken_l.add(lid)
        taken_s.add(sid)
        gone.discard(lid)
        row, lf, prof = by_lid[lid]
        c, sf = by_sid[sid]
        same_link = _int_or_none(prof.get("brain_id")) == sid
        base, legacy = _base_of(prof) if same_link else (None, False)
        origin = ""
        if same_link:
            raw = prof.get("sync_origin")
            if raw in (ORIGIN_BRAIN, ORIGIN_LOCAL):
                origin = str(raw)
            elif raw is None and str(row.get("source") or "") == SOURCE:
                origin = ORIGIN_BRAIN                  # 单向时期同步建的行（那时不记 sync_origin）
        pair = Pair(lid=lid, sid=sid, how=how, row=row, customer=c, lf=lf, sf=sf, origin=origin)
        pair.local_mirror = origin == ORIGIN_BRAIN and _local_mirror(row, prof, lf, base)
        pair.server_mirror = origin == ORIGIN_LOCAL and not legacy and _server_mirror(c, prof, sf, base)
        _merge(pair, base, legacy, owners, limits, plan, admin)
        plan.pairs.append(pair)

    # 1. 上次同步记下的对应关系；对不上的：管理员看全员，看不到就是删了；销售看不到的是别人名下的，一个字不动
    for lid, _row, _lf, prof in locals_:
        bid = _int_or_none(prof.get("brain_id"))
        if bid is None:
            continue
        if bid in by_sid and bid not in taken_s:
            link(lid, bid, HOW_LINKED)
        elif admin:
            gone.add(lid)
        else:
            unseen.add(lid)
    # 2. 记下来的「是同一家」（重复的那一份）。对上的那一家在手机端删了的（管理员看全员才认得出删），
    #    人认过是同一家的那一份接上（第二轮复核 N7：原先冻着，电脑端那一行再也对不上手机端剩下的那一家）
    for lid, _row, _lf, prof in locals_:
        also = [s for s in _id_list(prof.get("brain_also")) if s in by_sid and s not in taken_s]
        if lid in gone and also:
            link(lid, also[0], HOW_DECIDED)
            also = also[1:]
        for sid in also:
            dup_server.setdefault(sid, lid)
        sa = _int_or_none(prof.get("brain_same_as"))
        if sa is not None and lid not in taken_l and lid not in unseen:
            dup_local[lid] = sa

    def linkable_l(lid: int) -> bool:
        return lid not in taken_l and lid not in unseen and lid not in dup_local

    def linkable_s(sid: int) -> bool:
        return sid not in taken_s and sid not in dup_server

    # 3. 同名 → ERP 编号 → 名字键（全半角、大小写不分）
    idx_name: Dict[str, List[int]] = defaultdict(list)
    idx_no: Dict[str, List[int]] = defaultdict(list)
    idx_key: Dict[str, List[int]] = defaultdict(list)
    for sid, _c, f in servers:
        idx_name[f["name"]].append(sid)
        idx_key[name_key(f["name"])].append(sid)
        if f["customer_no"]:
            idx_no[f["customer_no"]].append(sid)
    for keyer, index, how in ((lambda f: f["name"], idx_name, HOW_NAME),
                              (lambda f: f["customer_no"], idx_no, HOW_ERP),
                              (lambda f: name_key(f["name"]), idx_key, HOW_NAME)):
        for lid, _row, lf, _p in locals_:
            if not linkable_l(lid):
                continue
            k = keyer(lf)
            if not k:
                continue
            for sid in index.get(k, ()):
                if linkable_s(sid) and (lid, sid) not in no_pairs:
                    link(lid, sid, how)
                    break
    # 4. 这一次人认定的「是同一家」：两家都没对上就对上；一边已经对上了别的，另一边就是重复的那一份
    for lid, sid in decided_list:
        if lid not in by_lid or sid not in by_sid:
            continue
        if linkable_l(lid) and linkable_s(sid):
            link(lid, sid, HOW_DECIDED)
        elif linkable_l(lid) and lid not in gone:
            dup_local[lid] = sid
            plan.new_same_as[lid] = sid
        elif linkable_s(sid):
            dup_server[sid] = lid
            plan.new_also.setdefault(lid, []).append(sid)
    plan.linked_gone = len(gone - taken_l)
    plan.unseen = len(unseen)

    def pushable_l(lid: int) -> bool:
        return linkable_l(lid) and lid not in gone

    # ── 可能是同一家
    evidence = all_evidence(snap, params, cancel)
    per_l: Dict[int, List[Candidate]] = defaultdict(list)
    per_s: Dict[int, List[Candidate]] = defaultdict(list)
    for (lid, sid), (why, score) in evidence.items():
        if (lid, sid) in no_pairs or lid not in by_lid or sid not in by_sid:
            continue
        l_link, s_link = linkable_l(lid), linkable_s(sid)
        if l_link and s_link:
            kind = KIND_FREE
        elif l_link and pushable_l(lid) and sid in taken_s:
            kind = KIND_LOCAL_DUP
        elif s_link and lid not in dup_local and (lid in taken_l or lid in unseen):
            kind = KIND_SERVER_DUP
        else:
            continue
        row, lf, _p = by_lid[lid]
        c, sf = by_sid[sid]
        cand = Candidate(lid=lid, sid=sid, row=row, customer=c, lf=lf, sf=sf, why=why, score=score,
                         kind=kind)
        if kind != KIND_SERVER_DUP:
            per_l[lid].append(cand)
        if kind != KIND_LOCAL_DUP:
            per_s[sid].append(cand)
    cap = max(1, int(params.max_candidates))
    keep: Set[Tuple[int, int]] = set()
    for group in list(per_l.values()) + list(per_s.values()):
        group.sort(key=lambda x: (-x.score, x.lid, x.sid))
        for cand in group[:cap]:
            keep.add(cand.key)
    seen_c: Set[Tuple[int, int]] = set()
    pool = [c for group in per_l.values() for c in group] + [c for group in per_s.values() for c in group]
    for cand in sorted(pool, key=lambda x: (x.lf["name"], -x.score, x.sid)):
        if cand.key in keep and cand.key not in seen_c:
            seen_c.add(cand.key)
            plan.candidates.append(cand)
    held_l = {c.lid for c in plan.candidates if c.kind != KIND_SERVER_DUP}
    held_s = {c.sid for c in plan.candidates if c.kind != KIND_LOCAL_DUP}
    plan.held_local, plan.held_server = len(held_l), len(held_s)

    # ── 只在一边的
    name_cap = limits.get("name")
    local_keys = {name_key(lf["name"]) for _lid, _row, lf, _p in locals_ if lf["name"]}
    server_keys = {name_key(f["name"]) for _sid, _c, f in servers}
    seen_s: Set[str] = set()
    for sid, c, f in servers:
        if not linkable_s(sid) or sid in held_s:
            continue
        key = name_key(f["name"])
        if key in local_keys or key in seen_s:
            plan.same_name_server += 1
            continue
        if name_cap and len(f["name"]) > name_cap:
            plan.too_long += 1
            continue
        seen_s.add(key)
        fields = dict(f)
        for col in _COLUMNS:
            limit = limits.get(col)
            if limit and len(fields[col]) > limit:
                fields[col] = ""
                plan.trimmed += 1
                if len(plan.trimmed_examples) < 3:
                    plan.trimmed_examples.append(f"{f['name']} 的{COL_ZH.get(col, col)}")
        if fields["customer_no"] and fields["customer_no"] in owners.local:
            fields["customer_no"] = ""
            plan.no_conflicts += 1
        plan.server_only.append(OneSide(key=f"S{sid}", side="server", ident=sid, name=f["name"],
                                        fields=fields, customer=c, orig=dict(f),
                                        default_on=not looks_like_junk(f["name"], params),
                                        owner=f["salesman"]))
    seen_l: Set[str] = set()
    for lid, row, lf, prof in locals_:
        if not pushable_l(lid) or lid in held_l or not lf["name"]:
            continue
        key = name_key(lf["name"])
        if key in server_keys or key in seen_l:
            plan.same_name_local += 1
            continue
        seen_l.add(key)
        fields = dict(lf)
        if admin and fields["customer_no"]:
            if fields["customer_no"] in owners.server:
                fields["customer_no"] = ""
                plan.no_conflicts += 1
            elif not erp_round_trips(fields["customer_no"]):
                fields["customer_no"] = ""
                plan.erp_unpushable += 1
        skipped = bool(prof.get("brain_push_skip"))
        plan.local_only.append(OneSide(
            key=f"L{lid}", side="local", ident=lid, name=lf["name"], fields=fields, row=row, orig=dict(lf),
            default_on=admin and not skipped and not looks_like_junk(lf["name"], params),
            owner=snap.runner, skipped_before=skipped))
    plan.pairs.sort(key=lambda p: (p.name, p.lid))
    plan.server_only.sort(key=lambda o: (not o.default_on, o.name))
    plan.local_only.sort(key=lambda o: (not o.default_on, o.name))
    return plan


# ════════════════════════════════════════════════════════════════════ 照清单写

@dataclass
class Choices:
    """人在清单上做的决定。没给的按清单上的缺省（勾 = `default_on` / 补格子缺省勾上 / 冲突缺省不动）。"""

    #: 勾选（补格子的 `Change.key`、只在一边的 `OneSide.key`）→ 勾没勾
    ticks: Dict[str, bool] = field(default_factory=dict)
    #: 两边不一样的那一格（`Conflict.key`）→ PICK_LOCAL / PICK_SERVER；没给 = 不动
    picks: Dict[str, str] = field(default_factory=dict)
    #: 这一次人说「不是同一家」的（本机 id, 服务器 id），写下来下次不再问
    not_same: Set[Tuple[int, int]] = field(default_factory=set)
    #: 人看过清单（清单窗交回来的为真）：只有看过的，没勾的才记成「人没勾」
    reviewed: bool = False

    def on(self, key: str, default: bool) -> bool:
        return bool(self.ticks.get(key, default))


@dataclass
class ApplyResult:
    local_created: int = 0
    local_rows: int = 0
    local_cells: int = 0
    server_created: int = 0
    #: 要建到手机端的那家，手机端已经有同名的了（直接对上，没再建）
    server_linked: int = 0
    server_rows: int = 0
    server_cells: int = 0
    #: 要建到电脑端的那家，电脑端已经有同名的了（没建）
    local_existing: int = 0
    #: 清单看过之后、写之前被人改过的格子（没动）
    changed_meanwhile: int = 0
    #: 两边不一样、这一次没选的格子
    conflicts_left: int = 0
    #: 「可能是同一家」还没定的对数
    undecided: int = 0
    #: 这一次记下的「不是同一家」/「是同一家（重复的那一份）」
    not_same_saved: int = 0
    dup_saved: int = 0
    #: 只在一边、没勾的（没建过去）
    skipped_server_only: int = 0
    skipped_local_only: int = 0
    #: 只有电话没有联系人姓名，电话没写到手机端
    no_contact_name: int = 0
    #: 手机端那位联系人原有的电话与电脑端不一样，没动
    phone_kept: int = 0
    #: ERP 编号这一期间被别家占了 / 写进备注读不回原样 / 这个账号写不到手机端，没写
    no_conflicts: int = 0
    erp_unpushable: int = 0
    erp_admin_only: int = 0
    #: 建到手机端时没拿到回应（可能已经建上了）
    uncertain_created: int = 0
    #: 手机端那边出错的原因；出错之后手机端剩下的活整个停了
    server_error: str = ""
    #: 单独某一家写不过去（服务器拒了）的家数
    server_refused: int = 0
    server_refused_example: str = ""
    #: 因为出错没做的手机端那几项
    server_skipped: int = 0
    #: 电脑端独有、这个账号不是管理员所以没建到手机端的
    not_admin_local_only: int = 0
    cancelled: bool = False
    #: 停下来时已经做了几项
    done: int = 0
    total: int = 0
    #: 结果那句话 = 开头一句（做了多少 / 两边已经一样了）+ 后面几句（没做的与为什么）
    lead: str = ""
    notes: List[str] = field(default_factory=list)
    message: str = ""

    def wrote_anything(self) -> bool:
        return bool(self.local_created or self.local_rows or self.server_created or self.server_rows
                    or self.server_linked or self.not_same_saved or self.dup_saved)

    def left_different(self) -> bool:
        """两边还留着不一样的（没选的、没认定的、没勾的、看不到的……），不能说「两边已经一样了」。"""
        return bool(self.conflicts_left or self.undecided or self.skipped_server_only
                    or self.skipped_local_only or self.not_admin_local_only or self.changed_meanwhile
                    or self.server_error or self.server_refused or self.cancelled)

    def server_done_text(self) -> str:
        """手机端那一半已经做了的（本机库写到一半出错时要说清楚：手机端那边是真改了的）。"""
        if not (self.server_created or self.server_rows or self.server_linked):
            return ""
        return (f"手机端已经新建 {self.server_created} 家、补改了 {self.server_rows} 家的格子"
                + (f"、对上了 {self.server_linked} 家同名的" if self.server_linked else "") + "。")


class SyncAborted(Exception):
    """照清单写到一半，本机库出错了。`result` 里是已经做了的（含手机端那一半），`cause` 是原来的异常。"""

    def __init__(self, result: ApplyResult, cause: BaseException) -> None:
        super().__init__(str(cause))
        self.result = result
        self.cause = cause


def _note_with_erp(note: Any, no: str) -> str:
    """把 ERP 编号写进账期备注：已经写着编号就只换编号，没写就接在后面；`no` 为空 = 把那一段清掉。"""
    text = str(note or "")
    m = _ERP_NO_RE.search(text)
    if no:
        if m:
            end = m.start(1) + len(m.group(1).rstrip(_ERP_TAIL))
            return text[:m.start(1)] + no + text[end:]
        return f"{text.rstrip()}；ERP编号 {no}" if text.strip() else f"ERP编号 {no}"
    return _ERP_SEG_RE.sub("", text, count=1).strip(" ，,；;。")


def server_patch(fresh: Customer, cells: Dict[str, str]) -> Tuple[Dict[str, Any], Set[str], Dict[str, int]]:
    """要写到手机端的几格 → 一次 PATCH（口径见文件头「手机端那一侧怎么写」）。
    返回 (patch, 真正写进去的列, 计数 {no_contact_name, phone_kept})。"""
    from bll.brain.drafts import ContactDraft

    patch: Dict[str, Any] = {}
    landed: Set[str] = set()
    counts = {"no_contact_name": 0, "phone_kept": 0}
    for col in ("short_name", "tax_no", "address"):
        if col in cells:
            patch[col] = cells[col] or None
            landed.add(col)
    if "bank" in cells or "bank_account" in cells:
        bank = cells["bank"] if "bank" in cells else (fresh.bank_name or "")
        account = cells["bank_account"] if "bank_account" in cells else (fresh.bank_account or "")
        info = {"bank": bank or None, "account": account or None}
        patch["bank_info"] = None if info["bank"] is None and info["account"] is None else info
        landed |= {c for c in ("bank", "bank_account") if c in cells}
    if "customer_no" in cells:
        patch["credit_note"] = _note_with_erp(fresh.credit_note, cells["customer_no"]) or None
        landed.add("customer_no")
    if "contact" in cells or "mobile" in cells:
        contacts = [ContactDraft.from_contact(c).to_payload() for c in fresh.contacts]
        primary = next((c for c in contacts if c.get("is_primary")), None)
        name = cells.get("contact")
        phone = cells.get("mobile")
        touched = False
        if name and (primary is None or norm_name(name) != norm_name(primary.get("name"))):
            # 主联系人换了个人（或原来没有）：**不改哪一位的名字**（改了，挂在他名下的会话记录就成了另一个人的），
            # 同名的那位标成主联系人，没有就加一位；原来那位留着、只是不再是主联系人。电话只在这边写了才写——
            # 这边没写电话就不动那一位原有的电话（复核 HIGH：原先写成了空）
            if primary is not None:
                primary["is_primary"] = False
            same = next((c for c in contacts if c is not primary
                         and norm_name(c.get("name")) == norm_name(name)), None)
            if same is not None:
                same["is_primary"] = True
                have = _clean_value("mobile", same.get("phone"))
                if phone and not have:
                    same["phone"] = phone
                elif phone and not same_value("mobile", phone, have):
                    counts["phone_kept"] += 1            # 他原有的电话不一样：不动（第二轮复核 N4）
                    phone = ""
            else:
                contacts.append({"name": name, "role": None, "phone": phone or None, "wechat": None,
                                 "note": None, "decision_role": None, "is_primary": True})
            touched = True
            landed.add("contact")
            if phone:
                landed.add("mobile")
        elif primary is None:
            if phone:
                counts["no_contact_name"] += 1     # 只有电话、没有姓名：服务器的联系人要有姓名
        elif name == "":
            # 电脑端没有联系人（人清掉的，或只有一个不知道是谁的电话）：手机端那一位**不再当主联系人**——不删人、
            # 不动他的电话（第二轮复核 N8：原先把那个不知道是谁的电话写到了王总头上）
            primary["is_primary"] = False
            touched = True
            landed.add("contact")
        elif phone is not None:
            primary["phone"] = phone or None
            touched = True
            landed.add("mobile")
        if touched:
            patch["contacts"] = contacts
    return patch, landed, counts


def create_payload(fields: Dict[str, str]) -> Tuple[Dict[str, Any], Dict[str, int]]:
    """只在电脑端的一家 → 建到手机端的请求体（只带有值的那几格，不带归属人）。"""
    body: Dict[str, Any] = {"name": fields["name"]}
    counts = {"no_contact_name": 0}
    for col in ("short_name", "tax_no", "address"):
        if fields.get(col):
            body[col] = fields[col]
    if fields.get("bank") or fields.get("bank_account"):
        body["bank_info"] = {"bank": fields.get("bank") or None, "account": fields.get("bank_account") or None}
    if fields.get("customer_no"):
        body["credit_note"] = f"ERP编号 {fields['customer_no']}"
    if fields.get("contact"):
        body["contacts"] = [{"name": fields["contact"], "phone": fields.get("mobile") or None,
                             "is_primary": True}]
    elif fields.get("mobile"):
        counts["no_contact_name"] += 1
    return body, counts


class _Writer:
    """本机库那一侧：每写几行提交一次；发请求之前调用方另外 `flush()` 一次（锁不许跨一次网络往返）。"""

    def __init__(self, conn: Any) -> None:
        self.conn = conn
        self.pending = 0

    def execute(self, sql: str, params: Iterable[Any]) -> int:
        """执行一句写；返回改到的行数（两个引擎上都是「匹配到的行数」，见 `dbapi` 的 FOUND_ROWS）。"""
        cur = self.conn.execute(sql, list(params))
        self.pending += 1
        count = int(getattr(cur, "rowcount", -1) or 0)
        if self.pending >= _COMMIT_EVERY:
            self.flush()
        return count

    def flush(self) -> None:
        if self.pending:
            self.conn.commit()
            self.pending = 0


def _fresh_row(conn: Any, lid: int) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM customers WHERE id = ?", (int(lid),)).fetchone()
    return dict(row) if row is not None else None


def _write_profile(writer: _Writer, lid: int, profile: Dict[str, Any], sets: Dict[str, Any]) -> None:
    sets = dict(sets)
    sets["profile_json"] = json.dumps(profile, ensure_ascii=False)
    assign = ", ".join(f"{k} = ?" for k in sets)
    writer.execute(f"UPDATE customers SET {assign} WHERE id = ?", [*sets.values(), int(lid)])


def _base_after(lf: Dict[str, str], sf: Dict[str, str], old: Optional[Dict[str, str]]) -> Dict[str, str]:
    """这一次之后两边一致的那几格记成新的 b；不一致的留着上次的 b（看得出哪边改过）。"""
    out: Dict[str, str] = {}
    for col in _COLUMNS:
        if same_value(col, lf[col], sf[col]):
            out[col] = lf[col]
        elif old is not None and col in old:
            out[col] = old[col]
    return out


def _bookkeeping(row: Dict[str, Any], sid: int, origin: str, lf: Dict[str, str], sf: Dict[str, str],
                 s_stamp: str) -> Optional[Dict[str, Any]]:
    """这一对写完之后本机那一行该记的来历（`brain_id` / `brain_updated_at` / `sync_base` / `sync_origin`）；
    与现在记着的一模一样就返回 None（不用写）。单向时期的 `brain_fields` 换成 `sync_base`。
    **换了一家对上时来历整份重记**（复核：原先留着上一家的 `sync_origin`）。"""
    prof = _profile_of(row)
    same_link = _int_or_none(prof.get("brain_id")) == int(sid)
    old_base = _base_of(prof)[0] if same_link else None
    new = dict(prof)
    new.pop("brain_fields", None)
    if not same_link:
        for k in ("sync_origin", "brain_synced_at", "sync_base", "brain_updated_at"):
            new.pop(k, None)
    new.update({"brain_id": int(sid), "brain_updated_at": str(s_stamp or ""),
                "sync_base": _base_after(lf, sf, old_base), "sync_origin": origin or ORIGIN_NONE})
    return None if new == prof else new


def _still_same(cells: Dict[str, Tuple[str, str]], current: Dict[str, str], r: ApplyResult) -> Dict[str, str]:
    """要写的几格里，这期间没被人改过的那几格（还是清单上看到的值）→ 要写的新值。
    **姓名与电话一起核**：有一样变了，两样都不写（复核：原先分开核，电话会落到另一个人名下）。"""
    ok = {col: new for col, (old, new) in cells.items() if same_value(col, current.get(col, ""), old)}
    if "contact" in cells and "mobile" in cells and (("contact" in ok) != ("mobile" in ok)):
        ok.pop("contact", None)
        ok.pop("mobile", None)
    r.changed_meanwhile += len(cells) - len(ok)
    return ok


def apply_plan(conn: Any, client: Any, plan: SyncPlan, choices: Optional[Choices] = None, *,
               cancel: Optional[Callable[[], bool]] = None,
               progress: Optional[Callable[[int, int], None]] = None) -> ApplyResult:
    """照清单与人的决定写两边（口径见文件头）。`conn` 本机库（调用方开、调用方关）；`client` 是 `BrainClient`
    （或同形状的假的）。`progress(做完几项, 一共几项)`；`cancel()` 每一项之前问一次。

    跑这一段的账号和读清单时不是同一个 → 抛 `BrainError("invalid", ACCOUNT_CHANGED)`，一个字没写；
    手机端出错不抛，记在结果里；本机库写到一半出错抛 `SyncAborted`（带着已经做了的）。"""
    choices = choices or Choices()
    runner, admin = who_is_running(client)
    if runner != plan.runner or admin != plan.admin:
        raise BrainError("invalid", ACCOUNT_CHANGED)
    r = ApplyResult()
    try:
        _apply(conn, client, plan, choices, r, cancel, progress)
    except Exception as exc:  # noqa: BLE001 - 本机库（或别的意外）出错：带着已经做了的往上交
        r.message = summary(plan, r)
        raise SyncAborted(r, exc) from exc
    r.message = summary(plan, r)
    return r


def _apply(conn: Any, client: Any, plan: SyncPlan, choices: Choices, r: ApplyResult,
           cancel: Optional[Callable[[], bool]], progress: Optional[Callable[[int, int], None]]) -> None:
    from bll.store.dbapi import IntegrityError

    stamp = clock.now_str()
    writer = _Writer(conn)
    state = {"server_ok": True}
    r.undecided = sum(1 for c in plan.candidates if c.key not in choices.not_same)
    # 本机各行的 ERP 编号归谁：开头一次读全，写的时候跟着改——查重不必每一对再问一次库
    # （共库上一次往返几十毫秒，一千多家就是好几分钟；2026-10-04 erpf-39 在真实形状的副本上量的）
    local_erp: Dict[str, int] = {}
    for x in conn.execute("SELECT id, customer_no FROM customers WHERE customer_no <> ''").fetchall():
        d = dict(x)
        local_erp.setdefault(str(d["customer_no"]).strip(), int(d["id"]))

    def server_failed(err: BrainError, what: str) -> None:
        if err.kind in _FATAL_KINDS:
            state["server_ok"] = False
            r.server_error = err.message
            _log(f"{what}：手机端出错，剩下的手机端那几项不做了：{err.kind}")
        else:
            r.server_refused += 1
            if not r.server_refused_example:
                r.server_refused_example = err.message
            _log(f"{what}：服务器没收（{err.kind}）")

    # ── 要做的几项
    pairs_work = []
    for pair in plan.pairs:
        local_cells: Dict[str, Tuple[str, str]] = {}
        server_cells: Dict[str, Tuple[str, str]] = {}
        for ch in pair.changes:
            if choices.on(ch.key, True):
                (local_cells if ch.side == "local" else server_cells)[ch.col] = (ch.old, ch.new)
        for cf in pair.conflicts:
            pick = choices.picks.get(cf.key, "")
            if pick == PICK_SERVER:
                for col, val in cf.server_cells.items():
                    local_cells[col] = (cf.local_cells.get(col, ""), val)
            elif pick == PICK_LOCAL:
                for col, val in cf.local_cells.items():
                    if col != "salesman":
                        server_cells[col] = (cf.server_cells.get(col, ""), val)
            else:
                r.conflicts_left += 1
        # 往手机端换联系人、两边电话本来一样时，电话一起带上（单发姓名会在手机端加出一位没有电话的主联系人，复核）。
        # 两边电话不一样时电话是清单上单独的一行，人去掉了勾就不写（第二轮复核 N2：原先又塞了回去）
        if "contact" in server_cells and "mobile" not in server_cells and pair.lf["mobile"] \
                and same_value("mobile", pair.lf["mobile"], pair.sf["mobile"]):
            server_cells["mobile"] = (pair.sf["mobile"], pair.lf["mobile"])
        pairs_work.append((pair, local_cells, server_cells))
    creates_local = [o for o in plan.server_only if choices.on(o.key, o.default_on)]
    creates_server = [o for o in plan.local_only if plan.admin and choices.on(o.key, o.default_on)]
    r.skipped_server_only = len(plan.server_only) - len(creates_local)
    if plan.admin:
        r.skipped_local_only = len(plan.local_only) - len(creates_server)
    else:
        r.not_admin_local_only = len(plan.local_only)
    decisions = len(choices.not_same) + len(plan.new_same_as) + len(plan.new_also)
    r.total = decisions + len(pairs_work) + len(creates_local) + len(creates_server)

    def step() -> bool:
        """做完一项：报进度；该停就停。返回 True = 接着做。"""
        r.done += 1
        if progress is not None:
            progress(r.done, r.total)
        if cancel is not None and cancel():
            r.cancelled = True
            return False
        return True

    if cancel is not None and cancel():
        r.cancelled = True
        return

    # ── 1. 记下人的决定：不是同一家 / 是同一家里重复的那一份 / 看过清单没勾的
    def remember(lid: int, change: Callable[[Dict[str, Any]], bool]) -> None:
        row = _fresh_row(conn, lid)
        if row is None:
            return
        prof = _profile_of(row)
        if change(prof):
            _write_profile(writer, lid, prof, {})

    for lid, sid in sorted(choices.not_same):
        def add_no(prof: Dict[str, Any], s: int = sid) -> bool:
            have = _id_list(prof.get("brain_not_same"))
            if s in have:
                return False
            prof["brain_not_same"] = sorted(set(have) | {int(s)})
            return True

        remember(lid, add_no)
        r.not_same_saved += 1
        if not step():
            break
    if not r.cancelled:
        for lid, sid in sorted(plan.new_same_as.items()):
            def set_same(prof: Dict[str, Any], s: int = sid) -> bool:
                prof["brain_same_as"] = int(s)
                prof.pop("brain_push_skip", None)
                return True

            remember(lid, set_same)
            r.dup_saved += 1
            if not step():
                break
    if not r.cancelled:
        for lid, sids in sorted(plan.new_also.items()):
            def add_also(prof: Dict[str, Any], add: Tuple[int, ...] = tuple(sids)) -> bool:
                have = _id_list(prof.get("brain_also"))
                more = [s for s in add if s not in have]
                if not more:
                    return False
                prof["brain_also"] = have + more
                return True

            remember(lid, add_also)
            r.dup_saved += len(sids)
            if not step():
                break
    if plan.admin and choices.reviewed and not r.cancelled:
        for item in plan.local_only:
            want_skip = not choices.on(item.key, item.default_on)
            if want_skip == item.skipped_before:
                continue

            def mark(prof: Dict[str, Any], skip: bool = want_skip) -> bool:
                if skip:
                    prof["brain_push_skip"] = True
                else:
                    prof.pop("brain_push_skip", None)
                return True

            remember(item.ident, mark)
    writer.flush()

    # ── 2. 对上的那几对：先手机端（重取、核过再写），再电脑端（重读、核过再写），最后记来历
    if not r.cancelled:
        for pair, local_cells, server_cells in pairs_work:
            sf_final = dict(pair.sf)
            s_stamp = str(pair.customer.updated_at or "")
            if server_cells:
                if not state["server_ok"]:
                    r.server_skipped += 1
                else:
                    writer.flush()                       # 发请求之前把本机已写的提交掉
                    try:
                        fresh = client.get_customer(pair.sid)
                    except BrainError as err:
                        server_failed(err, f"重取手机端的「{pair.server_name}」")
                    else:
                        ff = map_fields(fresh)
                        sf_final, s_stamp = ff, str(fresh.updated_at or "")
                        valid = _still_same(server_cells, ff, r)
                        no = valid.get("customer_no")
                        if no:
                            if not plan.admin:
                                valid.pop("customer_no")
                                r.erp_admin_only += 1
                            elif plan.server_erp.get(no, pair.sid) != pair.sid:
                                valid.pop("customer_no")
                                r.no_conflicts += 1
                            elif not erp_round_trips(no):
                                valid.pop("customer_no")
                                r.erp_unpushable += 1
                        patch, landed, counts = server_patch(fresh, valid)
                        r.no_contact_name += counts["no_contact_name"]
                        r.phone_kept += counts["phone_kept"]
                        if patch:
                            try:
                                after = client.update_customer(pair.sid, patch)
                            except BrainError as err:
                                server_failed(err, f"写手机端的「{pair.server_name}」")
                            else:
                                sf_final, s_stamp = map_fields(after), str(after.updated_at or "")
                                r.server_rows += 1
                                r.server_cells += len(landed)
            if not local_cells:
                book = _bookkeeping(pair.row, pair.sid, pair.origin, pair.lf, sf_final, s_stamp)
                if book is None:
                    if not step():                       # 两边一样、来历也记过了：一个字不写
                        break
                    continue
                # 只补记来历：按读清单时那一份「有条件地改」（这期间没人动过这一行才改到），一次往返；
                # 改不到（有人动过）再走下面重读的那条路
                sets: Dict[str, Any] = {}
                if pair.local_mirror:
                    sets["updated_at"] = stamp
                    book["brain_synced_at"] = stamp
                sets["profile_json"] = json.dumps(book, ensure_ascii=False)
                assign = ", ".join(f"{k} = ?" for k in sets)
                hit = writer.execute(
                    f"UPDATE customers SET {assign} WHERE id = ? AND profile_json = ? AND updated_at = ?",
                    [*sets.values(), int(pair.lid), str(pair.row.get("profile_json") or ""),
                     str(pair.row.get("updated_at") or "")])
                if hit:
                    if not step():
                        break
                    continue
            row = _fresh_row(conn, pair.lid)
            if row is None:                              # 这期间本机这一行被删了：不动
                r.changed_meanwhile += len(local_cells)
                if not step():
                    break
                continue
            lf_now = local_fields(row)
            sets: Dict[str, Any] = dict(_still_same(local_cells, lf_now, r))
            no = sets.get("customer_no")
            if no and local_erp.get(no, pair.lid) != pair.lid:
                sets.pop("customer_no")
                r.no_conflicts += 1
            elif no:
                local_erp[no] = pair.lid
            lf_final = dict(lf_now)
            lf_final.update(sets)
            new_prof = _bookkeeping(row, pair.sid, pair.origin, lf_final, sf_final, s_stamp)
            if sets or new_prof is not None:
                prof = new_prof if new_prof is not None else _profile_of(row)
                # 改了格子的、或本来就是没人碰过的镜像：`updated_at` 与 `brain_synced_at` 写同一时刻
                # （下次才认得出「没人改过」）；只改了来历的不动 `updated_at`（那是人改的时刻）
                if sets or pair.local_mirror:
                    sets["updated_at"] = stamp
                    prof["brain_synced_at"] = stamp
                _write_profile(writer, pair.lid, prof, sets)
            if any(k != "updated_at" for k in sets):
                r.local_rows += 1
                r.local_cells += sum(1 for k in sets if k != "updated_at")
            if not step():
                break
    writer.flush()

    # ── 3. 只在手机端的：建到电脑端（名字键已经有了就不建；撞上唯一索引也只算已经有了）
    if not r.cancelled and creates_local:
        have = {name_key(dict(x)["name"]) for x in conn.execute("SELECT name FROM customers").fetchall()}
        for item in creates_local:
            f = dict(item.fields)
            if name_key(f["name"]) in have:
                r.local_existing += 1
            else:
                no = f["customer_no"]
                if no and no in local_erp:
                    f["customer_no"] = ""
                    r.no_conflicts += 1
                elif no:
                    local_erp[no] = -1                   # 新建的这一行占了这个编号（id 用不上，只要占位）
                prof = {"brain_id": item.ident, "brain_updated_at": str(item.customer.updated_at or ""),
                        "brain_synced_at": stamp, "sync_origin": ORIGIN_BRAIN,
                        "sync_base": {c: f[c] for c in _COLUMNS if same_value(c, f[c], item.orig.get(c, ""))}}
                cols = ["name", "aliases_json", "source", "profile_json", "updated_at", *_COLUMNS]
                vals = [f["name"], "[]", SOURCE, json.dumps(prof, ensure_ascii=False), stamp,
                        *[f[c] for c in _COLUMNS]]
                try:
                    writer.execute(f"INSERT INTO customers({', '.join(cols)}) "
                                   f"VALUES({', '.join('?' * len(cols))})", vals)
                except IntegrityError:
                    r.local_existing += 1                # 共库的唯一索引认它是同名（排序规则比我们宽）
                else:
                    r.local_created += 1
                have.add(name_key(f["name"]))
            if not step():
                break
    writer.flush()

    # ── 4. 只在电脑端的：建到手机端（先把服务器整份再翻一次，同名的已经有了就直接对上）
    if not r.cancelled and creates_server:
        if not state["server_ok"]:
            r.server_skipped += len(creates_server)
        else:
            fresh_all: Optional[List[Customer]] = None
            try:
                fresh_all = fetch_all_customers(client, cancel=cancel)
            except BrainError as err:
                if err.kind == "cancelled":
                    r.cancelled = True
                else:
                    server_failed(err, "建到手机端之前重翻服务器")
                    r.server_skipped += len(creates_server)
            if fresh_all is not None:
                by_key: Dict[str, Customer] = {}
                erp_owner: Dict[str, int] = {}
                for c in fresh_all:
                    by_key.setdefault(name_key(c.name), c)
                    no = erp_no_from_note(c.credit_note)
                    if no and c.id is not None:
                        erp_owner.setdefault(no, int(c.id))
                for item in creates_server:
                    if not state["server_ok"]:
                        r.server_skipped += 1
                        if not step():
                            break
                        continue
                    row = _fresh_row(conn, item.ident)
                    if row is None or norm_name(row.get("name")) != item.name:
                        r.changed_meanwhile += 1         # 这期间被删了或改了名：不建
                        if not step():
                            break
                        continue
                    lf_now = local_fields(row)
                    fields = {"name": item.name}
                    for col in _COLUMNS:
                        if same_value(col, lf_now[col], item.orig.get(col, "")):
                            fields[col] = item.fields.get(col, "")
                        else:
                            fields[col] = ""             # 这期间被人改过的那一格不推（推的是清单上看到的）
                            r.changed_meanwhile += 1
                    existing = by_key.get(name_key(item.name))
                    made: Optional[Customer] = None
                    if existing is not None:
                        made = existing
                        r.server_linked += 1
                    else:
                        no = fields.get("customer_no", "")
                        if no and no in erp_owner:
                            fields["customer_no"] = ""
                            r.no_conflicts += 1
                        body, counts = create_payload(fields)
                        r.no_contact_name += counts["no_contact_name"]
                        writer.flush()
                        try:
                            made = client.create_customer(body)
                        except BrainError as err:
                            if getattr(err, "maybe_sent", False):
                                r.uncertain_created += 1
                            server_failed(err, f"把「{item.name}」建到手机端")
                        else:
                            r.server_created += 1
                            by_key[name_key(item.name)] = made
                            if made.id is not None and fields.get("customer_no"):
                                erp_owner.setdefault(fields["customer_no"], int(made.id))
                    if made is not None and made.id is not None:
                        prof = _profile_of(row)
                        for k in ("brain_push_skip", "brain_fields", "sync_base", "brain_synced_at"):
                            prof.pop(k, None)
                        prof.update({"brain_id": int(made.id), "brain_updated_at": str(made.updated_at or ""),
                                     "sync_base": _base_after(lf_now, map_fields(made), None),
                                     "sync_origin": ORIGIN_NONE if existing is not None else ORIGIN_LOCAL})
                        _write_profile(writer, item.ident, prof, {})
                        writer.flush()
                    if not step():
                        break
    writer.flush()


# ════════════════════════════════════════════════════════════════════ 说

def summary(plan: SyncPlan, r: ApplyResult) -> str:
    """写完之后的那句话：只说做了什么、没做什么、为什么（铁律 12：不接下一步）。
    顺手把开头那一句与后面几句分别记在 `r.lead` / `r.notes`。"""
    parts: List[str] = []
    if r.server_linked:
        parts.append(f"{r.server_linked} 家手机端这期间已经有了同名的，直接对上了。")
    if r.local_existing:
        parts.append(f"{r.local_existing} 家电脑端这期间已经有了同名的，没再建。")
    if r.conflicts_left:
        parts.append(f"两边不一样的 {r.conflicts_left} 处没动。")
    if r.undecided:
        parts.append(f"可能是同一家、还没认定的 {r.undecided} 对没动。")
    if r.dup_saved:
        parts.append(f"认定是同一家的里面，重复的那 {r.dup_saved} 份没建过去。")
    if r.changed_meanwhile:
        parts.append(f"{r.changed_meanwhile} 格在这期间被人改过，没动。")
    if r.skipped_server_only:
        parts.append(f"手机端 {r.skipped_server_only} 家没勾，没建到电脑端。")
    if r.skipped_local_only:
        parts.append(f"电脑端 {r.skipped_local_only} 家没勾，没建到手机端。")
    if r.not_admin_local_only:
        parts.append(f"电脑端独有的 {r.not_admin_local_only} 家没建到手机端：这个账号只看得到自己名下的客户。")
    if plan.linked_gone:
        parts.append(f"{plan.linked_gone} 家手机端已经没有了，电脑端那一行留着。")
    if plan.unseen:
        parts.append(f"{plan.unseen} 家电脑端对上的手机端客户这个账号看不到，没动。")
    if plan.same_name_server:
        parts.append(f"手机端有 {plan.same_name_server} 家与别的客户同名，没建到电脑端。")
    if plan.same_name_local:
        parts.append(f"电脑端有 {plan.same_name_local} 行与手机端别的客户同名，没建到手机端。")
    if plan.no_name:
        parts.append(f"手机端 {plan.no_name} 家没有名称，跳过了。")
    if plan.too_long:
        parts.append(f"{plan.too_long} 家名称超过共库那一列的长度，没建到电脑端。")
    conflicts_no = plan.no_conflicts + r.no_conflicts
    if conflicts_no:
        parts.append(f"{conflicts_no} 格 ERP 编号在另一边属于别的客户，没写。")
    unpushable = plan.erp_unpushable + r.erp_unpushable
    if unpushable:
        parts.append(f"{unpushable} 个 ERP 编号写进手机端的备注里读不回原样，没写过去。")
    if plan.not_mine:
        parts.append(f"{plan.not_mine} 格没写到手机端：那几家是别人名下的客户，这个账号看得见、改不了。")
    admin_only = plan.erp_admin_only + r.erp_admin_only
    if admin_only:
        parts.append(f"{admin_only} 格 ERP 编号没写到手机端：这个账号看不到别人名下的客户，查不了重。")
    if plan.trimmed:
        parts.append(f"{plan.trimmed} 格太长没写（{'、'.join(plan.trimmed_examples[:3])}）。")
    no_name_phone = plan.no_contact_name + r.no_contact_name
    if no_name_phone:
        parts.append(f"{no_name_phone} 家只有电话没有联系人姓名，电话没写到手机端。")
    kept = plan.phone_kept + r.phone_kept
    if kept:
        parts.append(f"{kept} 处手机端那位联系人原有的电话与电脑端不一样，没动。")
    if r.server_refused:
        parts.append(f"手机端没收下 {r.server_refused} 家的改动：{r.server_refused_example}")
    if r.server_error:
        text = f"手机端那边出错了：{r.server_error}"
        if r.server_skipped:
            text += f" 手机端剩下的 {r.server_skipped} 项没做。"
        parts.append(text)
    if r.uncertain_created:
        parts.append(f"{r.uncertain_created} 家建到手机端时没拿到回应，不确定建上没有。")
    if r.wrote_anything():
        lead = (f"电脑端新建 {r.local_created} 家、补改了 {r.local_rows} 家的格子；"
                f"手机端新建 {r.server_created} 家、补改了 {r.server_rows} 家的格子。")
    else:
        # 后面但凡还有一句没做的（看不到的、同名没建的、ERP 编号没写的……），两边就不是「已经一样了」
        lead = NOTHING_WRITTEN if (parts or r.left_different()) else ALL_SAME
    if r.cancelled:
        lead = f"中途停下了：{r.total} 项做了 {max(0, r.done)} 项，后面的没同步。" + (
            lead if r.wrote_anything() else "")
    r.lead, r.notes = lead, parts
    return lead + "".join(parts)
