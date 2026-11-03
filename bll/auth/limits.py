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
**别在别处读 `Identity.limits` / `Identity.scope`**——界面、bll 查询、AI 工具都调这里。

2026-11-01 权限管理（侧栏「权限管理」，`activity/access_activity.py`）再加三样
------------------------------------------------------------------------------
用户：「每一个人能看到和多少人相关的云文件夹」「能否看到公司知识库和 ai 规则也是需要做权限管理的。这个权限管理需要
手机版和电脑版共用」。
- **文件夹可见范围**（令牌 `p`，`Identity.scope`）：能看「和这几个人相关」的订单文件夹；「和谁相关」的判据在
  `bll/store/folder_people.py`（更改记录里谁建的、谁往里放过文件 ∪ 管理员指定）。None = 全部；认不出和谁相关的单看不见。
  与 `orders.confirmed_only` **一起管**（两样都要过）：拼 SQL 一律经 `orders_where` / `order_clause` / `order_id_clause`，
  别再单拼 `visible_sql`（那只是状态那一半）。问一单看不看得见走 `can_see(conn, 那一单)`（要订单 id 查库），
  `order_visible(状态)` 只剩状态那一半。有范围的人**照常能新建文件夹**（建的那一笔记在更改记录里，就是和他相关的）。
- **看不到公司知识库**（`kb.hidden`）：知识库里的公司知识、行业通识两段不摆，明言AI 不给他列 / 读知识页与参考资料。
- **看不到 AI 规则**（`rules.hidden`）：AI 规矩、归一词典两段不摆，整理页「转换规则」小窗、收件箱的「检查项」与
  「一句话写规矩」不开，明言AI 的规则工具不给他看。
  这两项**只管看**（用户拍板）：转格式照样按规则转、明言AI 回答照样用公司知识；看不到的那一样他也维护不了
  （`bll/auth/caps.has` 照这里收掉对应的维护权限）。判据 `can_view_kb` / `can_view_rules`。
- 账号服务那一半：`D:\\GlassApp\\server\\scopes.py`、`limits.py`（版本闸门：有这几样的账号要 1.11.0 及以上的电脑版 / 网页版）。
"""

from __future__ import annotations

CONFIRMED_ONLY = "orders.confirmed_only"
KB_HIDDEN = "kb.hidden"
RULES_HIDDEN = "rules.hidden"
#: 外协人员（2026-11-02 外协，账号服务 `server/outsource.py` 派生进 `l`）：只看发给自己的文件（`bll/store/file_shares.py`）
#: 所在的那几个文件夹、只看那几份文件；不能新建 / 导入 / 删 / 改；没有明言AI。别的限制与范围对他不再看——发给他的就是他能看的全部
SHARED_ONLY = "files.shared_only"
LIMITS = (CONFIRMED_ONLY, KB_HIDDEN, RULES_HIDDEN, SHARED_ONLY)
LIMIT_LABELS = {CONFIRMED_ONLY: "只看标过信息收集完全的订单文件夹",
                KB_HIDDEN: "看不到公司知识库",
                RULES_HIDDEN: "看不到 AI 规则",
                SHARED_ONLY: "外协人员（只看发给自己的文件）"}
#: 外协人员动不了东西时说的那一句、没有明言AI 那一句（结果，不指路——铁律 12）
READ_ONLY_SAID = "这个账号是外协人员，只能看发给自己的文件"
NO_AI_SAID = "这个账号是外协人员，没有明言AI"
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
    """订单文件夹只看标过「信息收集完全」的。（只这一样管新建文件夹：建出来是「信息收集中」，他自己看不见。）"""
    return has(CONFIRMED_ONLY, ident)


def is_outsourcer(ident=None) -> bool:
    """外协人员：只看发给自己的文件（2026-11-02）。"""
    return has(SHARED_ONLY, ident)


def read_only(ident=None) -> bool:
    """这个人在公司库里动不了东西（新建 / 导入 / 删 / 改 / 外发都不行）：目前只有外协人员。"""
    return is_outsourcer(ident)


def ensure_can_write(ident=None) -> None:
    """写公司库之前问一句：外协人员抛 ValueError（中文原因）。新建订单、导入、删文件 / 删单、改单据类型都走它。"""
    if read_only(ident):
        raise ValueError(READ_ONLY_SAID + "。")


def files_where(alias: str = "", ident=None, *, prefix: str = "") -> str:
    """「这份文件他看得见」那一截 SQL（不带 AND、不带参数），拼在**文件表**上；没有限制回空串。
    外协人员：只看发给他的那几份（`file_shares.files_sql`）。别的有限制的人：要经五路并集（files.order_id +
    `customer_overview._FILE_REFS`）挂在一个他看得见的单上（`orders_where`）；没归到任何文件夹的、只挂在他看不见的单上的都不列。
    `prefix` 同 `orders_where`（手机端自己写表名前缀）。"""
    ident = _identity(ident)
    col = (lambda c: f"{alias}.{c}") if alias else (lambda c: c)
    if is_outsourcer(ident):
        from bll.store import file_shares

        return file_shares.files_sql(str(getattr(ident, "username", "") or ""), col("id"), prefix=prefix)
    cond = orders_where("", ident, prefix=prefix)
    if not cond:
        return ""
    from bll.store.customer_overview import _FILE_REFS

    ok = f"SELECT id FROM {prefix}orders WHERE {cond}"
    parts = [f"{col('order_id')} IN ({ok})"] + [
        f"{col('id')} IN (SELECT {c} FROM {prefix}{table} WHERE {c} IS NOT NULL AND order_id IN ({ok}))"
        for table, c in _FILE_REFS]
    return "(" + " OR ".join(parts) + ")"


def can_view_kb(ident=None) -> bool:
    """看得见公司知识库（知识库里的公司知识、行业通识；明言AI 的知识页与参考资料工具）。"""
    return not has(KB_HIDDEN, ident)


def can_view_rules(ident=None) -> bool:
    """看得见 AI 规则（AI 规矩、归一词典、「转换规则」小窗、收件规则与检查项；明言AI 的规则工具）。"""
    return not has(RULES_HIDDEN, ident)


#: 知识库那几段（`activity/nav_map.KNOWLEDGE_SEGMENTS` 的 key）→ 看它要过哪一样限制。用户记忆是个人的、不在里面
TAB_VIEW = {"normalize": RULES_HIDDEN, "skills": RULES_HIDDEN, "pages": KB_HIDDEN, "industry": KB_HIDDEN}
#: 看不到时说的那一句（结果，不指路）
VIEW_HIDDEN_SAID = {KB_HIDDEN: "这个账号看不到公司知识库", RULES_HIDDEN: "这个账号看不到 AI 规则"}


def tab_visible(tab: str, ident=None) -> bool:
    """知识库的这一段他看不看得见（认不得的段、用户记忆恒看得见）。"""
    lim = TAB_VIEW.get(str(tab or ""))
    return not (lim and has(lim, ident))


def hidden_tabs(ident=None) -> tuple[str, ...]:
    """他看不见的那几段（照 `TAB_VIEW` 的先后）。"""
    ident = _identity(ident)
    return tuple(t for t in TAB_VIEW if not tab_visible(t, ident))


def tab_hidden_said(tab: str) -> str:
    return VIEW_HIDDEN_SAID.get(TAB_VIEW.get(str(tab or ""), ""), "")


def scope_people(ident=None) -> tuple[str, ...] | None:
    """文件夹可见范围：令牌 `p` 那几条（一条一个人，自己恒是第一条，`folder_people.split_entry`）；**None = 全部**。
    单机 / 没登录 / admin 恒 None（同 `has`）。写坏的条目扔掉（绝不拼进 SQL）。"""
    ident = _identity(ident)
    if ident is None or ident.via != "cloud" or not ident.authenticated:
        return None
    if str(ident.membership) == "admin":
        return None
    raw = getattr(ident, "scope", None)
    if raw is None:
        return None
    from bll.store.folder_people import split_entry

    return tuple(str(e).strip() for e in raw if split_entry(e)[0])


def scope_others(ident=None) -> list[tuple[str, str]] | None:
    """范围里除了自己之外的那几个人：[(键, 显示名)]（显示名没有就是账号）；None = 全部。"""
    entries = scope_people(ident)
    if entries is None:
        return None
    from bll.store.folder_people import split_entry

    ident = _identity(ident)
    me = f"u:{getattr(ident, 'username', '')}"
    out: list[tuple[str, str]] = []
    for e in entries:
        key, name = split_entry(e)
        if key and key != me and all(key != k for k, _n in out):
            out.append((key, name or key[2:]))
    return out


def restricted(ident=None) -> bool:
    """订单文件夹有没有看不见的（只看收集完全、有范围、或是外协人员）。拼 SQL 前先问它，没有就一个字都不拼。"""
    ident = _identity(ident)
    return confirmed_only(ident) or scope_people(ident) is not None or is_outsourcer(ident)


def orders_where(alias: str = "", ident=None, *, prefix: str = "") -> str:
    """「这一单他看得见」那一截 SQL（不带 AND、不带参数），拼在**订单表**上：`alias` 是订单表的别名（空 = 直接写列名）。
    状态（只看收集完全）与范围（和谁相关）两样都过；没有任何限制时回空串。
    外协人员（2026-11-02）只看发给他的文件所在的那几单（`file_shares.orders_sql`），别的两样对他不再看。
    `prefix`：子查询里 change_log / form_drafts 的表名前缀——给手机端服务端那种自己写 `erpf_` 表名的调用方
    （电脑版的 `dbapi` 自己翻表名，留空）。"""
    ident = _identity(ident)
    col = (lambda c: f"{alias}.{c}") if alias else (lambda c: c)
    if is_outsourcer(ident):
        from bll.store import file_shares

        return file_shares.orders_sql(str(getattr(ident, "username", "") or ""), col("id"), prefix=prefix)
    parts = []
    if confirmed_only(ident):
        parts.append(visible_sql(col("status")))
    entries = scope_people(ident)
    if entries is not None:
        from bll.store import folder_people

        parts.append(folder_people.visible_sql(folder_people.expand_entries(entries), col("id"), prefix=prefix))
    return " AND ".join(parts)


def held(ident=None) -> tuple[str, ...]:
    """这个人现在有哪几项限制（按词表顺序；文件夹范围不在里面，走 `scope_said`）。设置页「账号与权限」显示用。"""
    ident = _identity(ident)
    return tuple(k for k in LIMITS if has(k, ident))


def visible_sql(col: str = "status") -> str:
    """「这一单他看得见」那一截 SQL（不带 AND、不带参数）：`col` 是订单状态那一列怎么写（带别名就带着）。
    有没有限制由调用方判（`confirmed_only`），这里只拼条件。"""
    codes = ", ".join(f"'{c}'" for c in VISIBLE_CODES)
    return f"({col} IN ({codes}) OR SUBSTR({col}, 1, {len(_SUPPLEMENTED_PREFIX)}) = '{_SUPPLEMENTED_PREFIX}')"


def order_clause(alias: str = "", ident=None) -> str:
    """拼进订单查询的那一截：有限制时 ` AND <orders_where>`，没有时空串。
    `alias` 空 = 直接写列名。值是常量、不走参数（拼进去的几处有的已经排好了参数列表）。"""
    cond = orders_where(alias, ident)
    return f" AND {cond}" if cond else ""


def order_id_clause(column: str, ident=None) -> str:
    """拼进「挂在某一单上的东西」（任务单、合同、核对记录…）查询的那一截：有限制时
    ` AND <column> IN (SELECT id FROM orders WHERE <看得见>)`（没挂单的也不列），没有时空串。"""
    cond = orders_where("", ident)
    return f" AND {column} IN (SELECT id FROM orders WHERE {cond})" if cond else ""


def order_visible(status, ident=None) -> bool:
    """一单（**只按它的状态**）他看不看得见——范围那一半要订单 id 查库，走 `can_see`。"""
    if not confirmed_only(ident):
        return True
    from bll.widgets.card_text import is_marked_complete

    return is_marked_complete(status)


def can_see(conn, order, ident=None) -> bool:
    """一单他看不看得见：`order` 是那一单的行（要有 id；带着 status 就先按状态判，省一次查库）。"""
    ident = _identity(ident)
    if not restricted(ident):
        return True
    if order is None:
        return False
    row = order if isinstance(order, dict) else dict(order)
    if "status" in row and not order_visible(row.get("status"), ident):
        return False
    oid = row.get("id")
    if oid is None:
        return False
    return bool(visible_order_ids(conn, [oid], ident))


def visible_order_ids(conn, ids, ident=None) -> set[int]:
    """这几单里他看得见的那几单（没有限制时原样交回）。"""
    ident = _identity(ident)
    ids = {int(i) for i in ids if i is not None}
    cond = orders_where("", ident) if ids else ""
    if not cond:
        return ids
    got: set[int] = set()
    seq = sorted(ids)
    for k in range(0, len(seq), 900):
        part = seq[k:k + 900]
        rows = conn.execute(
            f"SELECT id FROM orders WHERE id IN ({','.join('?' * len(part))}) AND {cond}",
            tuple(part)).fetchall()
        got.update(int(r["id"] if hasattr(r, "keys") else r[0]) for r in rows)
    return got


#: 碰到他看不见的那一单时说的那句（结果，不指路——铁律 12）。只看收集完全那一种（2026-10-20 起的原句，用例钉着）；
#: 有文件夹范围时括号里照实际说，走 `hidden_tail` / `hidden_said`
HIDDEN_TAIL = "不在你能看的范围里（只看标过信息收集完全的订单文件夹）"
HIDDEN_SAID = "这一单" + HIDDEN_TAIL
NEW_FOLDER_SAID = "这个账号只看标过信息收集完全的订单文件夹，不能新建"
SCOPE_SAID = "只看和自己相关的订单文件夹"
SCOPE_SAID_OTHERS = "只看和自己及另外 {n} 个人相关的订单文件夹"


def scope_said(ident=None) -> str:
    """文件夹范围说成一句（没有范围回空串）：「那一单不在你能看的范围里（…）」的括号里用。"""
    others = scope_others(ident)
    if others is None:
        return ""
    return SCOPE_SAID_OTHERS.format(n=len(others)) if others else SCOPE_SAID


#: 外协人员碰到不是发给他的那一单 / 那份文件时括号里那一句
OUTSOURCER_SAID = "只看发给自己的文件"


def hidden_tail(ident=None) -> str:
    """「不在你能看的范围里（…）」：括号里照这个人实际有的几样说（两样都有就都说）。外协人员只说那一句。"""
    ident = _identity(ident)
    if is_outsourcer(ident):
        return f"不在你能看的范围里（{OUTSOURCER_SAID}）"
    why = []
    if confirmed_only(ident):
        why.append(LIMIT_LABELS[CONFIRMED_ONLY])
    said = scope_said(ident)
    if said:
        why.append(said)
    return f"不在你能看的范围里（{'；'.join(why)}）" if why else "不在你能看的范围里"


def hidden_said(ident=None) -> str:
    return "这一单" + hidden_tail(ident)
