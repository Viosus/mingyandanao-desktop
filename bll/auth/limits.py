"""按人按公司的限制（少给的）：判据只此一处（2026-10-20）。

由来
----
用户 2026-10-20：「给王德石建立一个锦绣前程的账号，给到的权限是pro，然后他有一条特殊规则：
只能看到被标记已确认的云文件夹」。会员等级只有三档、能力（`bll/auth/caps.py`）是「多给」的，
都表达不了「少看一样东西」，所以账号服务另起一个词表 `l`（`server/limits.py`，随 gls1 令牌下发），这里认它。

一项
----
- `orders.confirmed_only`：订单文件夹（云文件夹）只看状态是「已确认」（`orders.status = 'confirmed'`）的。
  文件跟着文件夹走：只看这些文件夹名下的文件（五路并集，`customer_overview.order_file_rows` 那份判据），
  没归到任何文件夹的文件也不看。新建订单文件夹对他关掉（用户拍板「新建键对他灰掉」）：建出来是草稿，他自己看不见。

判据（`has`）
------------
- 单机模式 / 没登录 → 没有限制（没登录连不上公司库，单机的库是这台机器自己的）；
- admin → 没有限制（账号服务那边同样恒没有）；
- 否则看令牌里的 `l`。
老版本电脑版不认 `l`：账号服务按登录时报的版本号拦下（`service.login_payload` 的 `client_version`），所以不会漏看。

**这不是安全边界**：公司库的应用账号对 `erpf_*` 表整表可读，限制管的是这个程序给他看什么（同「低权限账号不显示单价」）。
**别在别处读 `Identity.limits`**——界面、bll 查询、AI 工具都调这里。
"""

from __future__ import annotations

CONFIRMED_ONLY = "orders.confirmed_only"
LIMITS = (CONFIRMED_ONLY,)
LIMIT_LABELS = {CONFIRMED_ONLY: "只看已确认的订单文件夹"}
#: 他看得见的那一种状态（`bll/widgets/card_text.STATUS_ZH` 的「已确认」）
CONFIRMED = "confirmed"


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
    """订单文件夹只看「已确认」的。"""
    return has(CONFIRMED_ONLY, ident)


def held(ident=None) -> tuple[str, ...]:
    """这个人现在有哪几项限制（按词表顺序）。设置页「账号与权限」显示用。"""
    ident = _identity(ident)
    return tuple(k for k in LIMITS if has(k, ident))


def order_clause(alias: str = "", ident=None) -> str:
    """拼进订单查询的那一截：有限制时 ` AND <alias>.status = 'confirmed'`，没有时空串。
    `alias` 空 = 直接写 `status`。值是常量、不走参数（拼进去的几处有的已经排好了参数列表）。"""
    if not confirmed_only(ident):
        return ""
    col = f"{alias}.status" if alias else "status"
    return f" AND {col} = '{CONFIRMED}'"


def order_id_clause(column: str, ident=None) -> str:
    """拼进「挂在某一单上的东西」（任务单、合同、核对记录…）查询的那一截：有限制时
    ` AND <column> IN (SELECT id FROM orders WHERE status = 'confirmed')`（没挂单的也不列），没有时空串。"""
    if not confirmed_only(ident):
        return ""
    return f" AND {column} IN (SELECT id FROM orders WHERE status = '{CONFIRMED}')"


def order_visible(status, ident=None) -> bool:
    """一单（按它的状态）他看不看得见。"""
    return not confirmed_only(ident) or str(status or "") == CONFIRMED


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
            f"SELECT id FROM orders WHERE id IN ({','.join('?' * len(part))}) AND status = ?",
            (*part, CONFIRMED)).fetchall()
        got.update(int(r["id"] if hasattr(r, "keys") else r[0]) for r in rows)
    return got


#: 碰到他看不见的那一单时说的那句（结果，不指路——铁律 12）
HIDDEN_TAIL = "不在你能看的范围里（只看已确认的订单文件夹）"
HIDDEN_SAID = "这一单" + HIDDEN_TAIL
NEW_FOLDER_SAID = "这个账号只看已确认的订单文件夹，不能新建"
