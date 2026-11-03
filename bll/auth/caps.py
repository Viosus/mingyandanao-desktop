"""知识库与 AI 规则的维护权限：判据只此一处（2026-09-29）。

由来
----
用户 2026-09-29：「话术库和归一词典其实就是 ai 规则……记录库和公司知识应属于知识库，都是需要建表云保存、
云维护的，而且用户需要有可以维护的权限（具体权限需要能分发）」。拍板：权限归**明之言的账号系统**
（glassauth，`D:\\GlassApp\\server\\caps.py`），按「人 + 公司」分发、随 gls1 令牌下发在 `c`；
只有 admin 默认有；分配在设置页（admin）与服务器命令行。

三项
----
- `kb.edit`    维护知识库：公司知识、记录库——改、删、关掉、从文件导入、新增直接生效；
- `rules.edit` 维护 AI 规则：AI 规矩（2026-09-30 起含转换规则，是公司知识表里「类型 = 规矩」的页）、
  话术库、归一词典——改、删、关掉、导入、新增直接生效；
- `kb.review`  审核确认：上面五样里「待确认」的 → 已确认（确认了才发给模型 / 才生效）。
没有这三项的人**只能提议**：新增一律存成待确认（由各 store 按 `can` 的结果降级），不能改、删、审核。

判据（`has`）
------------
- 单机模式（没启用账号系统）→ 全有。与「导入成本模型价表」那道门把单机当 admin 同一口径；
- 没登录 / 登录失效 → 全没有；
- admin → 全有（管理员不会把自己锁在外面；账号服务那边同样恒全有）；
- 令牌里没有 `c`（账号服务还没升级、老令牌）→ 全没有（= 只有 admin 默认有）；
- 否则看 `c` 里有没有这一项；
- 2026-11-01：看不到公司知识库（`kb.hidden`）就没有「维护知识库」，看不到 AI 规则（`rules.hidden`）就没有「维护 AI 规则」，
  两样都看不到就没有「审核确认」——判据在 `bll/auth/limits.py`，令牌里的 `c` 照旧。

**别在别处读 `Identity.caps`**——判据写两份，就会出现界面让按、存的时候拦（或反过来）。
界面置灰、bll 闸门、对话工具的 `requires_cap` 都调这里。
"""

from __future__ import annotations

KB_EDIT = "kb.edit"
RULES_EDIT = "rules.edit"
KB_REVIEW = "kb.review"
CAPS = (KB_EDIT, RULES_EDIT, KB_REVIEW)
#: 外发给外协（2026-11-02 外协，账号服务 `server/outsource.py` 派生进 `c`）：把订单文件夹里的文件发给外协人员（`bll/store/file_shares`）。
#: 外协人员自己恒没有；admin 恒有；单机全有
SHARE_OUT = "files.share_out"
CAPS = (KB_EDIT, RULES_EDIT, KB_REVIEW, SHARE_OUT)
CAP_LABELS = {KB_EDIT: "维护知识库", RULES_EDIT: "维护 AI 规则", KB_REVIEW: "审核确认", SHARE_OUT: "外发给外协"}


def _identity(ident=None):
    if ident is not None:
        return ident
    try:
        from bll.auth.service import current_identity

        return current_identity()
    except Exception:  # noqa: BLE001 - 判不出是谁就当没有权限（闸门往紧的方向错）
        return None


def has(cap: str, ident=None) -> bool:
    """这个人有没有这一项。`ident` 不给就现取当前身份。"""
    ident = _identity(ident)
    if ident is None:
        return False
    if ident.via == "standalone":
        return True
    if not ident.authenticated:
        return False
    if str(ident.membership) == "admin":
        return True
    if cap == SHARE_OUT:
        # 外协人员自己不能外发（2026-11-02）：判据在 `bll/auth/limits.is_outsourcer`
        from bll.auth import limits

        if limits.is_outsourcer(ident):
            return False
    got = ident.caps
    if not (bool(got) and cap in got):
        return False
    # 看不到的那一样维护不了（2026-11-01 权限管理：知识库 / AI 规则「能不能看」是限制，`bll/auth/limits.py`）。
    # 审核确认管两样：两样都看不到才收掉
    from bll.auth import limits

    if cap == KB_EDIT:
        return limits.can_view_kb(ident)
    if cap == RULES_EDIT:
        return limits.can_view_rules(ident)
    if cap == KB_REVIEW:
        return limits.can_view_kb(ident) or limits.can_view_rules(ident)
    return True


def granted(ident=None) -> tuple[str, ...]:
    """这个人现在有哪几项（按词表顺序）。设置页「账号与权限」显示用。"""
    ident = _identity(ident)
    return tuple(c for c in CAPS if has(c, ident))


def denied_said(cap: str) -> str:
    """没这一项时说的那句（结果，不带「去找谁」之类的指路——铁律 12）。"""
    return f"没有「{CAP_LABELS.get(cap, cap)}」权限"


def check(cap: str, ident=None) -> tuple[bool, str]:
    """(有没有, 没有时那一句)。"""
    ok = has(cap, ident)
    return ok, "" if ok else denied_said(cap)
