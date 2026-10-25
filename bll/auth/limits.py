"""按人按公司的限制（少给的）：判据只此一处（2026-10-20）。

由来
----
用户 2026-10-20：「给王德石建立一个锦绣前程的账号，给到的权限是pro，然后他有一条特殊规则：
只能看到被标记已确认的云文件夹」。会员等级只有三档、能力（`bll/auth/caps.py`）是「多给」的，
都表达不了「少看一样东西」，所以账号服务另起一个词表 `l`（`server/limits.py`，随 gls1 令牌下发），这里认它。

一项
----
- `orders.confirmed_only`：订单文件夹（云文件夹）只看**标过「信息收集完全」**的。2026-10-24 订单状态按阶段重做
  （`bll/widgets/card_text.STATUS_ZH`）之后用户拍板「标过一次『收集完全』就一直看得见」：状态是 `complete`、
  之后变成 `supplemented:N`（信息N次补充完成）的都看得见；从没标过的（`collecting` / `topping_up`）看不见。
  库里还没改写的旧码里 confirmed / quoted / delivered / closed 都是确认过才走到的，一并看得见（`VISIBLE_CODES`）。
  2026-10-20 到 10-24 之间的口径是「只认已确认一种，已报价 / 已交付 / 已关闭看不见」，已取代。
  文件跟着文件夹走：只看这些文件夹名下的文件（五路并集，`customer_overview.order_file_rows` 那份判据），
  没归到任何文件夹的文件也不看。新建订单文件夹对他关掉（用户拍板「新建键对他灰掉」）：建出来是「信息收集中」，他自己看不见。
  限制的键名 `orders.confirmed_only` 是账号服务那边的词，不跟着改。

判据（`has`）
------------
- 单机模式 / 没登录 → 没有限制（没登录连不上公司库，单机的库是这台机器自己的）；
- admin → 没有限制（账号服务那边同样恒没有）；
- 否则看令牌里的 `l`。
老版本电脑版不认 `l`：账号服务按登录时报的版本号拦下（`service.login_payload` 的 `client_version`），所以不会漏看。

SQL 那一截（`visible_sql`）
--------------------------
`(status IN ('complete', …旧码…) OR SUBSTR(status, 1, 13) = 'supplemented:')`，**常量拼接、不走参数、不用 LIKE**：
`bll/store/dbapi.py` 对带参数的语句做 `query % args`，SQL 字面量里的 `%` 会被当成格式符（那份文件头明写「LIKE 的模式都走参数」），
而拼这一截的几处查询本来就带着别的参数；SUBSTR 两边数据库写法一致。

**这不是安全边界**：公司库的应用账号对 `erpf_*` 表整表可读，限制管的是这个程序给他看什么（同「低权限账号不显示单价」）。
**别在别处读 `Identity.limits`**——界面、bll 查询、AI 工具都调这里。
"""

from __future__ import annotations

CONFIRMED_ONLY = "orders.confirmed_only"
LIMITS = (CONFIRMED_ONLY,)
LIMIT_LABELS = {CONFIRMED_ONLY: "只看标过信息收集完全的订单文件夹"}
#: 他看得见的那几种固定的码：新码 `complete` + 库里还没改写的旧码（`card_text.LEGACY_STATUS` 里翻成 complete 的那几个）。
#: `supplemented:N` 的码不固定，SQL 里按前缀认（`visible_sql`）、Python 里按 `card_text.is_marked_complete` 认
VISIBLE_CODES = ("complete", "confirmed", "quoted", "delivered", "closed")
_SUPPLEMENTED_PREFIX = "supplemented:"


def _identity(ident=None):
    if ident is not None:
        return ident
    try:
        from bll.auth.service import current_identity

        return current_identity()
    except Exception:  # noqa: BLE001 - 判不出是谁：连公司库那道闸也会拦下，这里不另加限制
        return None


def has(limit: str, ident=None) -> bool:
    """这个人有没有这一项限制。`ident` 不给就现取当前身份。"""
    ident = _identity(ident)
    if ident is None or ident.via != "cloud" or not ident.authenticated:
        return False
    if str(ident.membership) == "admin":
        return False
    return limit in (getattr(ident, "limits", None) or ())


def confirmed_only(ident=None) -> bool:
    """订单文件夹只看标过「信息收集完全」的。"""
    return has(CONFIRMED_ONLY, ident)


def held(ident=None) -> tuple[str, ...]:
    """这个人现在有哪几项限制（按词表顺序）。设置页「账号与权限」显示用。"""
    ident = _identity(ident)
    return tuple(k for k in LIMITS if has(k, ident))


def visible_sql(col: str = "status") -> str:
    """「这一单他看得见」那一截 SQL（不带 AND、不带参数）：`col` 是订单状态那一列怎么写（带别名就带着）。
    有没有限制由调用方判（`confirmed_only`），这里只拼条件。"""
    codes = ", ".join(f"'{c}'" for c in VISIBLE_CODES)
    return f"({col} IN ({codes}) OR SUBSTR({col}, 1, {len(_SUPPLEMENTED_PREFIX)}) = '{_SUPPLEMENTED_PREFIX}')"


def order_clause(alias: str = "", ident=None) -> str:
    """拼进订单查询的那一截：有限制时 ` AND (<alias>.status IN (…) OR …)`，没有时空串。
    `alias` 空 = 直接写 `status`。值是常量、不走参数（拼进去的几处有的已经排好了参数列表）。"""
    if not confirmed_only(ident):
        return ""
    col = f"{alias}.status" if alias else "status"
    return f" AND {visible_sql(col)}"


def order_id_clause(column: str, ident=None) -> str:
    """拼进「挂在某一单上的东西」（任务单、合同、核对记录…）查询的那一截：有限制时
    ` AND <column> IN (SELECT id FROM orders WHERE <看得见>)`（没挂单的也不列），没有时空串。"""
    if not confirmed_only(ident):
        return ""
    return f" AND {column} IN (SELECT id FROM orders WHERE {visible_sql('status')})"


def order_visible(status, ident=None) -> bool:
    """一单（按它的状态）他看不看得见。"""
    if not confirmed_only(ident):
        return True
    from bll.widgets.card_text import is_marked_complete

    return is_marked_complete(status)


def visible_order_ids(conn, ids, ident=None) -> set[int]:
    """这几单里他看得见的那几单（没有限制时原样交回）。"""
    ids = {int(i) for i in ids if i is not None}
    if not ids or not confirmed_only(ident):
        return ids
    got: set[int] = set()
    seq = sorted(ids)
    for k in range(0, len(seq), 900):
        part = seq[k:k + 900]
        rows = conn.execute(
            f"SELECT id FROM orders WHERE id IN ({','.join('?' * len(part))}) AND {visible_sql('status')}",
            tuple(part)).fetchall()
        got.update(int(r["id"] if hasattr(r, "keys") else r[0]) for r in rows)
    return got


#: 碰到他看不见的那一单时说的那句（结果，不指路——铁律 12）
HIDDEN_TAIL = "不在你能看的范围里（只看标过信息收集完全的订单文件夹）"
HIDDEN_SAID = "这一单" + HIDDEN_TAIL
NEW_FOLDER_SAID = "这个账号只看标过信息收集完全的订单文件夹，不能新建"
