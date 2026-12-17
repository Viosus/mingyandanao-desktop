"""这家厂的公司库里有没有某一类数据：明言AI 的几个工具只给有那一类数据的厂摆出来（2026-12-12）。

由来
----
联动调价台账（`bll/pricing/price_adjust.py`）与订单包规则（`bll/parsers/wl_settle.py`）是一家厂、一份合同、一个项目
自己的约定，2026-12-12 起存在那一家自己的公司库里（零 DDL，`form_drafts` 里 `order_id` 空着的几行）。查联动调价单价、
出价格确认书草案、给台账加一版、给提料单分类、补单反查原单、查结算要附的资料，这几个工具只对库里真有这些数据的厂
有用；别的厂的模型看见它们只会白占工具表、或者去调一个只会回「没有」的工具。所以工具登记时写上要哪一类数据
（`ToolSpec.needs_data`），这一份记着眼前这个库里有哪几类。

口径
----
- 判据只此一份（`KEYS`）：`price_adjust` 问 `price_adjust.has_ledger`，`order_package` 问 `wl_settle.has_rules`；
- 按库记（`bll/store/db_identity.db_key`，两家厂的库各记各的），记 `TTL_S` 秒。`refresh(conn)` 由对话服务在每一轮开头
  拿这一轮那条连接调一次：过期了才查（每一类一条 SELECT），没过期一条语句都不发；
- `offered` 只读记下的那一份、永不碰库（`tools.tool_schemas` 每次调模型之前都要调）；一次都没查过 = 不摆；
- 查的时候出错：那一类照上一次记下的算（没记过就算没查成），这一次不算查过、下一轮再查；原因只进 stderr；
- `why_not` 是被拦下时那半句原因：查过、没有 =「公司库里没有…」，没查成 =「没查成公司库里有没有…」
  （铁律 3：没查成不说成没有）。

台账与规则写进库之后（写种子的脚本、明言AI 给台账加一版），别的电脑最晚 `TTL_S` 秒之后的那一轮就摆出这几个工具。
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Callable, Dict, FrozenSet, Optional, Tuple

#: 记多久（秒）：过了这么久，下一轮开头再查一次
TTL_S = 600


def _has_ledger(conn) -> bool:
    from bll.pricing.price_adjust import has_ledger

    return has_ledger(conn)


def _has_rules(conn) -> bool:
    from bll.parsers.wl_settle import has_rules

    return has_rules(conn)


def _has_project(conn) -> bool:
    from bll.projects.store import has_project

    return has_project(conn)


def _has_erp(conn) -> bool:  # noqa: ARG001 - 不看库：看的是这里是不是电脑版、本厂资料里有没有 ERP 地址
    """明言AI 读得了 ERP 没有（2026-12-14「ERP」那一组）：电脑版（没绑网页请求上下文——员工自己的 ERP 账号只存在本人电脑上）
    而且本厂资料里写了 ERP 地址。不是公司库里的数据，但同样「这家厂有才摆」，借这一份的缓存与拦法。"""
    from bll import context
    from bll.erp_web import configured_url

    return context.current() is None and bool(configured_url())


def _has_relay(conn) -> bool:  # noqa: ARG001 - 不看库：看的是公司库配置里有没有合规的 relay 段
    """明言AI 查得了 ERP 中转库没有（2026-12-17「ERP 中转库」那一组）。"""
    from bll import erp_relay

    return erp_relay.configured()


def _is_desktop(conn) -> bool:  # noqa: ARG001 - 不看库：看的是这里是不是电脑版
    """电脑版（没绑网页请求上下文）：「提议启用助手」那张卡、订单助手卡只在电脑版有（2026-12-14）。"""
    from bll import context

    return context.current() is None


#: 数据键 → (看这个库里有没有的函数, 这一类叫什么)
KEYS: Dict[str, Tuple[Callable, str]] = {
    "price_adjust": (_has_ledger, "联动调价台账"),
    "order_package": (_has_rules, "订单包规则"),
    "project": (_has_project, "项目文件夹"),
    "erp": (_has_erp, "ERP 地址"),
    "relay": (_has_relay, "ERP 中转库"),
    "desktop": (_is_desktop, "电脑版"),
}
#: 被拦下时不照「公司库里没有…」说的那几类（不是公司库里的数据）
_MISSING_SAID: Dict[str, str] = {"erp": "这里读不了 ERP（网页版，或本厂资料里没有 ERP 地址）",
                                  "relay": "这家厂没有配 ERP 中转库",
                                  "desktop": "网页版没有助手的卡"}

#: 库的短名 → (查过的时刻；None = 上一次有一类没查成、下一轮再查, 有的那几类, 没查成过的那几类)
_CACHE: Dict[str, Tuple[Optional[float], FrozenSet[str], FrozenSet[str]]] = {}
_LOCK = threading.Lock()


def _db() -> str:
    from bll.store.db_identity import db_key

    return db_key()


def _entry():
    key = _db()
    with _LOCK:
        return _CACHE.get(key)


def refresh(conn) -> FrozenSet[str]:
    """一轮开头调：记下的过期了（或上一次有一类没查成）就拿 `conn` 查一遍，交回这个库里有的那几类。永不抛。"""
    key = _db()
    now = time.monotonic()
    with _LOCK:
        got = _CACHE.get(key)
    if got is not None and got[0] is not None and now - got[0] < TTL_S:
        return got[1]
    before = got[1] if got is not None else frozenset()
    have, unknown, failed = set(), set(), False
    for name, (check, _thing) in KEYS.items():
        try:
            if check(conn):
                have.add(name)
        except Exception as exc:  # noqa: BLE001 - 查不成不该拦住对话：照上一次记下的算
            failed = True
            print(f"[company_data] 没查成「{name}」: {exc!r}", file=sys.stderr, flush=True)
            if name in before:
                have.add(name)
            else:
                unknown.add(name)
    result = frozenset(have)
    with _LOCK:
        _CACHE[key] = (None if failed else now, result, frozenset(unknown))
    return result


def due() -> bool:
    """记下的那一份该不该再查（一次没查过、过期了、上一次有一类没查成）。不碰库（整理页露出来时问它，该查才在后台查）。"""
    got = _entry()
    return got is None or got[0] is None or time.monotonic() - got[0] >= TTL_S


def offered(name: str) -> bool:
    """眼前这个库里有没有这一类数据（照记下的那一份；一次都没查过 = 没有）。不碰库。`name` 空 = 不要数据，恒有。"""
    if not name:
        return True
    got = _entry()
    return got is not None and name in got[1]


def why_not(name: str) -> str:
    """一个要这一类数据的工具被拦下时那半句原因：有 = 空串；查过、没有 =「公司库里没有…」；
    没查过、没查成 =「没查成公司库里有没有…」。"""
    if offered(name):
        return ""
    thing = KEYS[name][1] if name in KEYS else name
    got = _entry()
    if name in _MISSING_SAID and (got is None or name not in got[2]):
        return _MISSING_SAID[name]
    if got is None or name in got[2]:
        return f"没查成公司库里有没有{thing}"
    return f"公司库里没有{thing}"
