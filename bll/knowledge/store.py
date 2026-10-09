"""`knowledge_pages` 表的唯一写入口（界面与 AI 工具共用，SQL 不许散到别处）。

范式照 `bll/skills/store.py`：函数返回 (是否变更, 中文人话)。三态同一套：
``pending`` 不进提示词；``confirmed`` 进；``hidden`` 只用来关掉一页随包的内容
（随包文件在应用里删不了）。改过的页**退回 pending**——改过的内容没人看过，
不能顶着「已确认」的名义继续约束 AI。

**表可能还没建**（共库上 `erpf_app` 没有建表权，锦绣前程那一套 2026-09-29 才由管理员建上）：
每个函数都兜住 1146 / no such table，返回的那句话点名表名，只认这一种。

**AI 规则也存在这里**（2026-09-30）：「类型 = 规矩」的页就是 AI 规则。改 / 关掉 / 删 / 导入规则要
「维护 AI 规则」权限，另外三类（公司知识）要「维护知识库」（`_edit_caps`）；确认都要「审核确认」。
**没有这张表的权限**（1142）另说一句，而且**不断言表已经建了**：MySQL 先查权限再开表，
对一张不存在又没授过权的表同样回 1142（0.9.0 放行审的复核实测口径）。读与写各自带上「什么没成」，
读的时候不许说「没存进去」。别的错只说没成、请稍后再试；异常类名与原文只进日志（铁律 6）
——**别写「详情记在日志里」**：装出来的程序没有配日志文件，那句话指向一个不存在的东西。

确认与二选一的结构性修补（2026-10-04 用户拍板，四条都按推荐）
------------------------------------------------------------
审计在临时库上复现过的几处「查得出、拦不住」，闸门都落在这里（界面与对话同一道）：
- **同一条规则的几个版本**（判据 `versions.same_rule`）：`set_status` 确认时，同一组里还有另一个待确认或
  已确认的版本就不确认、点名是哪一条；同一批选了同一组的两条，两条都不确认；确认 S-数字 而 S 空着时，
  同一事务里把 slug 改回 S——不改回去，它按 `(owner, slug)` 盖不住随包那一条，两种写法一起发给模型。
- **关掉会连带关掉随包那一条**（`sources.merge` 遇到已关掉的行，把同 slug 的随包页一起弹掉）：
  待确认、又和随包同 slug 的行**不关**，照实说会连带关掉谁；已确认的随包改法，缺省「退回随程序发的」——
  **改回待确认**，不删（删了改法的正文就没了，退回待确认能再确认回来，「关掉」本来就是能恢复的口径）；
  `with_shipped=True` 才连随包那一条一起关。
- **二选一**（`resolve_conflict`）：要关的随包 slug 被库里一行占着时不再补插遮盖行（原先撞唯一索引、
  只回「没改成。」，而同一事务里留下的那条已经被改成已确认、没有回滚）；删掉待确认的那条之后留下的是
  S-数字、S 空出来了就改回 S；任何一步出错先回滚。
- **驳回**：只有「审核确认」的人能驳回待确认的提议（`reject_pending`）；已生效的关掉、删除仍要维护权限。
  驳回（以及二选一驳回、删除待确认的规则）在同一事务里记一笔 `change_log`（`kb_rule_reject`，字段 = 标题、
  改后 = 正文）：原先别的电脑迁移旧规则时按这份正文的指纹跳过、不再交一遍；迁移 2026-10-05 删了（D14），
  这一笔照记——「更改记录」看得见是谁驳回了什么，收件箱「这一单不算缺」那一格也按它认出交上去的规则被驳回了
  （`bll/inbox/answers._gone_fate`）。

落回基名（2026-10-04 复核，三轮各两个复核者实跑过）
--------------------------------------------------
上面那几条只在基名**空着**时才改名。不要的那条已确认时它被改成「已关掉」、原地占着 S，留下的那条就停在 S-数字 上
——那一行已关掉的从此是唯一把随包原条挡在外面的东西：删掉 / 改 / 退回它，随包原条和留下的那条一起发给模型，程序与
AI 都查不出来；反过来关掉 / 退回 / 删掉留下的那条，这一条规矩整条从提示词里消失。所以：
- **基名上只压着一行「已关掉」的时候换位**（`_move_home`）：确认 S-数字（`_confirm_gate`）、二选一留下的那条
  （`resolve_conflict`）都落回 S，那一行已关掉的换到它原来的 slug 上（它不生效，挪到哪儿都一样）；
- 关掉（`_hide_gate`）按随包那一组认（S 与 S-数字），不按 slug 精确认：S-数字 缺省「退回随程序发的」也落回 S；
  同一组还有另一个已确认的版本时照关这一条、那一条落回 S（老客户端两条一起确认过的残局，缺省退回会让随包原条和它
  一起生效）；退回待确认、改过的 S-数字同样落回 S（`_pending_moves` / `_settle_home`）；删掉 / 驳回之后按库里现在
  的样子再落一遍（`_heal_after_delete`）；
- **二选一「留随程序发的那条」**：不要的那条正占着它的位置（页签上那一份是旧的，别人刚确认了它）就关掉后挪开，
  压着它的别的已关掉的行一样挪开——原先人点的是「留它」，它反而被关了；
- **留下的是自己的个人规则、不要的是公司共享的、已经生效的**：只在他自己名下放一行「已关掉」（`_personal_cover`），
  原先关的是全公司那一条；
- **改文件里那一条**（`add_file_edit`）：那个位置上已经有一行库里的就不另存 -2，照那一行说一句。

收件规则（2026-10-04 用户拍板「收件箱的检查规则写进规则库」）
----------------------------------------------------------
一条收件规则就是这张表里 kind=rule、feature=inbox 的一行，程序照它判 AI收件箱里「这一项算不算缺」，**不发给 AI**
（`bll/inbox/policy.py`）。写入口这几道闸都在这里，界面、对话、导入同一道：
- **新增 / 修改**（`_add_page` / `update_page`）：页上带着收件规则的任一样记号（`policy.looks_inbox`）就过
  `policy.write_problems`——按公司下发的开关关着时只回一句事实「这家公司还没开收件规则」、不存；开着时核句式
  （点名第几行）与列值：类型是规矩、owner 空（个人页能自己建自己确认，等于不经审核）、「客户」那一格空
  （老版装配按它命中、会带进提示词，客户只写在正文里）、版式 / 阶段 / 单据是缺省；命中词只许是程序补的那个记号
  （`INBOX_SENTINEL`，老版装配按命中词找，只有它一个时老版才一次都不带），没写就补上。
  **收件规则一律存成待确认**：确认只走 `set_status` / `resolve_conflict` 那一条路，那里有确认闸。
- **确认时再核一遍**（`_inbox_confirm_gate`）：开关、句式、「适用」（被老版编辑器强转成「都适用」的拒）；
  再看**和已确认的收件规则说法相反没有**（评审第 5 条：同一档说法相反的两条原先能一条条确认，确认之后收件箱
  按「算缺」判，审核的人当场却看不到另一条已经被压住）——相反就不确认，回「和已确认的「A」（编号 N）说法相反，
  这一条没确认」；同一批选了互相说法相反的几条，几条都不确认。判据是 `policy.review_conflicts` 的「矛盾」。
- **二选一的方向闸**（`resolve_conflict`）：不许「留收件规则、关别的规则」——收件规则只管收件箱催不催，管不着
  写单据、对话、核对的规则；反过来（留写单据的规则、驳回 / 关掉收件规则）照常。
- **每一次新增、修改、状态变化、删除各记一笔 `change_log`**（`INBOX_ACTIONS`，实体 = 知识库条目，字段 = 标题、
  改后 = 正文；修改时改前 = 原正文）：确认、改过之后「谁改的」那一格就换了人，「哪天哪条规则让一批单变成齐了」
  原先查不出来。驳回待确认的照旧记 `kb_rule_reject`。
- 说法跟着换：收件规则待确认时说「确认之前不会拿来判缺」，生效说「下一轮收件核对开始生效」——原先那句
  「确认之前不会发给 AI」对它是假话（它确认了也不发给 AI）。
- **驳回 / 关掉 / 删掉之后接一句它是从哪一单交的**（`_proposed_tail` → `bll/inbox/answers.proposed_said`，评审第 12 条：
  审核的人的判断要回得到提议的那一单）：那一单还标着「这一单不算缺」的也点名。提交之后只读，读不出就不说，
  不许把驳回本身拦下来。那一单的悬停另由收件箱现查（`answers.rule_fates`）。

存完当场确认（2026-10-05，格式页「转换规则」小窗；用户拍板「有审核权限的人在小窗里存就生效，没有的照知识库那样待确认」）
--------------------------------------------------------------------------------------------------------
`confirm_now`：存还是走 `add_page` / `update_page` / `add_file_edit`（一律待确认），存成了再交给 `set_status` 确认——
不另开一条「存成已确认」的路（`add_page` 收 status=confirmed 那条会绕过版本那道闸）。闸门拦下来就留在待确认，
那一句原样交回小窗。
"""

from __future__ import annotations

import logging

from dataclasses import replace

from bll import clock
from bll.knowledge.model import (
    INBOX_FEATURE,
    INBOX_SENTINEL,
    MEMORY_KIND,
    RULE_KIND,
    STATUS_ZH,
    Page,
    is_inbox_page,
    is_inbox_rule,
    is_rule,
    join_terms,
    normalize,
    slugify,
    split_terms,
    validate_keys,
)

TABLE = "knowledge_pages"

#: 驳回一条待确认的规则提议时记进 change_log 的动作名（原先迁移旧规则时按它找驳回过的正文，迁移 2026-10-05 删了；
#: 收件箱认「交上去的规则被驳回了」还按它，`bll/inbox/answers._gone_fate`）
REJECT_ACTION = "kb_rule_reject"

#: 收件规则每一次变动记进 change_log 的动作（文件头「收件规则」最后几条）：新增 / 修改 / 改成哪种状态 / 删除。
#: 中文名在 `bll/store/changelog.ACTION_ZH`
INBOX_ACTIONS = {"add": "kb_inbox_rule_add", "edit": "kb_inbox_rule_edit", "confirmed": "kb_inbox_rule_confirm",
                 "hidden": "kb_inbox_rule_hide", "pending": "kb_inbox_rule_pending", "delete": "kb_inbox_rule_delete"}

#: `policy.review_conflicts` 里「说法相反」那一类叫什么（同 `conflicts.KINDS` 的第一个）
_OPPOSED_KIND = "矛盾"

#: 表还没建时说给人听的那句。**点名表名与文档那一节，不点脚本**（脚本不随包发到工厂机器）
#: 0.9.0 放行审：原先写「所以这些页现在只在这台机器上」，而表没建时新写、改过的页**哪儿都没存**
#: （`add_page` 失败就返回，快照只照抄库里读到的页），人照这句话以为存在本机了，切走就没了
#: 2026-09-28 铁律 12：这一族的话只说结果与原因，不再接「请管理员照《装机与部署》…」
#: 「请稍后再试；一直不行请联系管理员」「到知识库的「公司知识」页确认」这类下一步。
MISSING_SAID = ("公司库里还没有存公司知识的那张表（erpf_knowledge_pages），所以现在新写、改过的页都"
                "存不进去（知识文件里的页照常能看、能用）。")

_COLUMNS = ("id", "slug", "owner", "feature", "layout", "stage", "doc_kind", "customer",
            "match_terms", "kind", "title", "body", "priority", "status", "source_ref",
            "heading_path", "file_id", "created_at", "updated_at", "updated_by")


def is_missing_table(exc: Exception) -> bool:
    """这个错是不是「那张表还没建」。**只认这一种**——别的错要原样报出去。"""
    said = str(exc).lower()
    return (TABLE in said
            and ("no such table" in said or "doesn't exist" in said or "1146" in said))


#: 应用账号没有那张表的权限（1142）时说的那句。**不说「表已经建了」**：MySQL 先查权限再开表，
#: 表不存在而又没授过权时回的同样是 1142；也不说「没存进去」——读的时候也会撞上它，
#: 「什么没成」由调用方那一格（`_trouble` 的 `what`）说
DENIED_SAID = ("应用账号没有公司库里存公司知识的那张表（erpf_knowledge_pages）的权限，可能是表还没建，"
               "也可能是建了没授权。")

_LOG = logging.getLogger(__name__)


def is_denied(exc: Exception) -> bool:
    """这个错是不是「没有这张表的权限」（MySQL 1142 …command denied… for table 'erpf_knowledge_pages'）。
    表可能在也可能不在——见 `DENIED_SAID` 上面那段。"""
    said = str(exc).lower()
    return TABLE in said and ("1142" in said or "command denied" in said)


def _trouble(exc: Exception, what: str) -> str:
    """库那边出错时给人看的那句：没建表 / 没权限各说各的（前面带上「什么没成」），
    别的错只说没成；类名与原文只进日志。"""
    if is_missing_table(exc):
        return MISSING_SAID
    if is_denied(exc):
        return f"{what}：{DENIED_SAID}"
    _LOG.warning("公司知识：%s：%s: %s", what, type(exc).__name__, exc)
    return f"{what}。"


def row_to_page(row) -> Page:
    get = (lambda k: row[k]) if not isinstance(row, dict) else row.get
    page = Page(slug=str(get("slug") or ""), title=str(get("title") or ""),
                body=str(get("body") or ""))
    page.db_id = int(get("id"))
    page.id = f"db:{page.db_id}"
    page.owner = str(get("owner") or "")
    page.feature = str(get("feature") or "any")
    page.layout = str(get("layout") or "any")
    page.stage = str(get("stage") or "global")
    page.doc_kind = str(get("doc_kind") or "")
    page.customer = str(get("customer") or "")
    page.match_terms = split_terms(get("match_terms"))
    page.kind = str(get("kind") or "doc")
    try:
        page.priority = int(get("priority") or 2)
    except (TypeError, ValueError):
        page.priority = 2
    page.status = str(get("status") or "pending")
    page.source = "db"
    page.source_ref = str(get("source_ref") or "")
    page.heading_path = str(get("heading_path") or "")
    fid = get("file_id")
    page.file_id = int(fid) if fid not in (None, "") else None
    page.updated_at = str(get("updated_at") or "")
    page.updated_by = str(get("updated_by") or "")
    return page


def unique_slug(conn, owner: str, slug: str, *, exclude_id: int | None = None) -> str:
    """同一个 owner 下 slug 唯一；撞了就补 -2 / -3。"""
    base = slug or "page"
    got = base
    n = 1
    while True:
        row = conn.execute(f"SELECT id FROM {TABLE} WHERE owner = ? AND slug = ?",
                           (owner, got)).fetchone()
        if row is None or (exclude_id is not None and int(row["id"]) == exclude_id):
            return got
        n += 1
        got = f"{base}-{n}"


def load_for_prompt(conn, owner: str = "") -> tuple[list[Page], str]:
    """装配要用的页：公司共享的 + 这个人自己的；只取 confirmed（进提示词）与 hidden（用来关掉随包页）。
    返回 (页, 取不到的原因)。"""
    try:
        rows = conn.execute(
            f"SELECT * FROM {TABLE} WHERE status IN ('confirmed', 'hidden')"
            " AND (owner = '' OR owner = ?) ORDER BY id", (owner or "",)).fetchall()
    except Exception as exc:  # noqa: BLE001 - 表没建 / 库不通都不该让装配崩
        if is_missing_table(exc):
            return [], MISSING_SAID
        return [], _trouble(exc, "从公司库读知识页没成")
    return [row_to_page(r) for r in rows], ""


def list_pages(conn, *, owner: str | None = None, status: str = "", feature: str = "",
               layout: str = "", kind: str = "", keyword: str = "", rules: bool | None = None,
               limit: int = 500) -> tuple[list[Page], str]:
    """界面列表用。`owner=None` = 公司共享的 + 所有人的（管理视角）；传字串 = 公司的 + 这个人的。
    `rules`：True 只列规矩（AI 规则）、False 只列另外三类（公司知识）、None 都列。
    待确认排最前，其次新的在前（照话术库页的排序惯例）。"""
    sql = f"SELECT * FROM {TABLE} WHERE 1=1"
    params: list = []
    if owner is not None:
        sql += " AND (owner = '' OR owner = ?)"
        params.append(owner)
    if rules is True:
        sql += " AND kind = ?"
        params.append(RULE_KIND)
    elif rules is False:
        sql += " AND kind <> ?"
        params.append(RULE_KIND)
    if kind != MEMORY_KIND:
        # 「我的记忆」只在明说要它时列（2026-10-06）：「公司知识」「AI 规矩」两个页签与管理视角都不摆别人的记忆
        sql += " AND kind <> ?"
        params.append(MEMORY_KIND)
    for col, val in (("status", status), ("feature", feature), ("layout", layout), ("kind", kind)):
        if val:
            sql += f" AND {col} = ?"
            params.append(val)
    if keyword:
        sql += " AND (title LIKE ? OR body LIKE ? OR customer LIKE ? OR match_terms LIKE ?)"
        params += [f"%{keyword}%"] * 4
    sql += (" ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT ?")
    params.append(max(1, int(limit)))
    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return [], MISSING_SAID
        return [], _trouble(exc, "从公司库读知识页没成")
    return [row_to_page(r) for r in rows], ""


def _me() -> str:
    try:
        from bll.knowledge.sources import current_owner_name

        return current_owner_name()
    except Exception:  # noqa: BLE001 - 认不出是谁就当谁都不是（闸门往紧的方向错）
        return ""


def _denied(cap: str, owners) -> str:
    """维护权限的闸门（2026-09-29，`bll/auth/caps.py`）：公司共享的页（owner 为空）与别人的页要这一项，
    **自己的个人页不拦**——维护自己的东西不用人授权。返回拒绝的那句；空串 = 放行。"""
    from bll.auth import caps

    me = _me()
    owners = list(owners)
    if owners and all(o and o == me for o in owners):
        return ""
    ok, why = caps.check(cap)
    return "" if ok else why


def own_rule(page) -> bool:
    """这一条是不是「我自己」的规则：类型是规矩、归属是现在登录的这个人（收件规则只能是公司共享，不算）。

    2026-10-08 用户：「用户需要能单门看到属于『我自己』的规则，这些规则不用审核能直接用」——所以新增、改过
    都**直接是已确认**（`_add_page` / `update_page`），不退回待确认、不等审核。它只发给这个人自己的模型
    （装配按归属挑，`assemble._keys_ok`），审核管的是全公司共用的那一份。"""
    owner = str(getattr(page, "owner", "") or "")
    return bool(owner) and is_rule(page) and not is_inbox_page(page) and owner == _me()


def _edit_caps(kinds) -> list[str]:
    """改 / 关掉 / 删 / 导入这几类页要哪几项（2026-09-30）：规矩（= AI 规则）要「维护 AI 规则」，
    另外三类（公司知识）要「维护知识库」；一次动到两类就两项都要。"""
    from bll.auth import caps

    kinds = {str(k or "") for k in kinds} or {""}
    need = []
    if any(k != RULE_KIND for k in kinds):
        need.append(caps.KB_EDIT)
    if RULE_KIND in kinds:
        need.append(caps.RULES_EDIT)
    return need


def _denied_all(need, owners) -> str:
    """`need` 里每一项都过一遍 `_denied`；第一项不过就返回那一句。"""
    for cap in need:
        why = _denied(cap, owners)
        if why:
            return why
    return ""


def _rows_of(conn, ids: list[int]) -> tuple[list[str], list[str]]:
    """这几行的 (归属, 类型)。一行都没找到时归属当公司共享（闸门往紧的方向错）。"""
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT owner, kind FROM {TABLE} WHERE id IN ({marks})", list(ids)).fetchall()
    owners = [str(r["owner"] or "") for r in rows] or [""]
    kinds = [str(r["kind"] or "") for r in rows]
    return owners, kinds


def _pages_of(conn, ids: list[int]) -> list[Page]:
    """这几个编号现在在库里的样子（找不到的不在里面）。"""
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE id IN ({marks})", list(ids)).fetchall()
    return [row_to_page(r) for r in rows]


def _rule_rows(conn, owners) -> list[Page]:
    """这几个归属下的全部规则（各种状态都在）——认「同一条规则的几个版本」要看它们。"""
    owners = sorted({str(o or "") for o in owners}) or [""]
    marks = ",".join("?" * len(owners))
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE kind = ? AND owner IN ({marks})",
                        [RULE_KIND, *owners]).fetchall()
    return [row_to_page(r) for r in rows]


def _slot_row(conn, owner: str, slug: str) -> Page | None:
    """(归属, slug) 这个位置上现在是哪一行（一个位置最多一行，唯一索引管着）。"""
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE owner = ? AND slug = ?",
                       (owner or "", slug)).fetchone()
    return row_to_page(row) if row is not None else None


def _move_home(conn, page_id: int, home: str) -> bool:
    """把这一行挪进 `home` 那个位置（同一条规则的基名 / 随包规则的 slug）。在调用方的事务里；回「挪了没有」。

    2026-10-04 复核（文件头「落回基名」那一条）：原先只在 home 空着时才挪——home 上压着一行「已关掉」的
    （二选一刚关掉的上一个版本、`with_shipped` 关掉的、一行遮盖行）就停在 S-数字 上，那一行已关掉的从此是唯一
    把随包原条挡在外面的东西：删掉它、退回它，随包原条和留下的那条一起发给模型；反过来关掉留下的那条，
    这一条规矩整条从提示词里消失。所以 home 上是一行「已关掉」的时候**换位**：它挪到这一行原来的 slug 上
    （它不生效，挪到哪儿都一样，只是不再压着同 slug 的文件里那一条），这一行进 home。
    home 上是一行还在用的（待确认 / 已确认）：不动——那是同一条规则的另一个版本，版本那道闸管它。"""
    got = _pages_of(conn, [int(page_id)])
    if not got or not home or got[0].slug == home:
        return False
    me = got[0]
    slot = _slot_row(conn, me.owner, home)
    if slot is None:
        conn.execute(f"UPDATE {TABLE} SET slug = ? WHERE id = ?", (home, me.db_id))
        return True
    if slot.status != "hidden":
        return False
    # 唯一索引管着 (owner, slug)：占着的那一行先挪到一个临时的 slug 上（slugify 出来的 slug 里不会有「~」）
    conn.execute(f"UPDATE {TABLE} SET slug = ? WHERE id = ?", (f"~{home}~{me.db_id}", slot.db_id))
    conn.execute(f"UPDATE {TABLE} SET slug = ? WHERE id = ?", (home, me.db_id))
    conn.execute(f"UPDATE {TABLE} SET slug = ? WHERE id = ?", (me.slug, slot.db_id))
    return True


def _move_off(conn, page: Page) -> str:
    """一行「已关掉」的挪离它占着的位置（换一个撞名补的 -数字）：它不生效，挪到哪儿都一样，只是不再压着同 slug 的
    文件里那一条（二选一「留随程序发的那条」、删掉它所替的那个版本之后用）。在调用方的事务里；回挪到的 slug。"""
    new = unique_slug(conn, page.owner, page.slug)
    conn.execute(f"UPDATE {TABLE} SET slug = ? WHERE id = ?", (new, page.db_id))
    return new


def _filed_word(page) -> str:
    """文件里的那一条怎么称呼（同知识库页签「来源」那一列）：本机文件里的 / 随程序发的。"""
    return "本机文件里的" if getattr(page, "source", "") == "local" else "随程序发的"


def _rollback(conn) -> None:
    """出错时先回滚：半截事务不许留在连接上（同一条连接之后可能还会被接着用，没提交的那半截会跟着下一次提交落库）。"""
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 回滚本身出错（连接已断 / 测试替身没有这个方法）就算了
        pass


def _record_reject(conn, page: Page, who: str = "") -> None:
    """驳回一条待确认的规则提议：在调用方的事务里记一笔 change_log（字段 = 标题、改后 = 正文）。
    `changelog.record` 本身绝不抛（日志是旁路，不是闸门）。"""
    from bll.store import changelog

    note = "；".join(s for s in (f"提议人 {page.updated_by}" if page.updated_by else "",
                                 f"驳回 {who}" if who else "", page.source_ref,
                                 f"slug {page.slug}") if s)
    changelog.record(conn, action=REJECT_ACTION, entity_kind="knowledge_page", entity_id=page.db_id,
                     field=page.title, new=page.body, note=note, commit=False)


def _named(page: Page) -> str:
    """「「玻璃配置写全称」（编号 8）」。"""
    return f"「{page.title}」（编号 {page.db_id}）"


# ---------------------------------------------------------------- 收件规则（文件头「收件规则」）

def _looks_inbox(page) -> bool:
    """带不带收件规则的任一样记号（写入口的判据，`policy.looks_inbox`：不看类型）。"""
    from bll.inbox import policy

    return policy.looks_inbox(page)


def _inbox_problems(page: Page) -> list[str]:
    """写入口那一道（新增、修改）：带着收件规则的记号就交给 `policy.write_problems`（开关、句式、列值），
    再看命中词——只许是程序补的那个记号。不带记号的页回空（`write_problems` 先看记号，不读收件清单）。"""
    from bll.inbox import policy

    problems = list(policy.write_problems(page))
    if problems or not policy.looks_inbox(page):
        return problems
    extra = [t for t in page.match_terms if t != INBOX_SENTINEL]
    if extra:
        problems.append(f"收件规则不用命中词，这一格写着「{'、'.join(extra)}」")
    return problems


def _joined(problems) -> str:
    """几条问题接成一句（不带句末的句号）。"""
    return "；".join(str(p).rstrip("。") for p in problems)


def _record_inbox(conn, what: str, page: Page, *, old: str = "", note: str = "",
                  order_id: int | None = None) -> None:
    """收件规则的一笔 change_log（在调用方的事务里；`changelog.record` 本身绝不抛）：字段 = 标题、改后 = 正文。"""
    from bll.store import changelog

    changelog.record(conn, action=INBOX_ACTIONS[what], entity_kind="knowledge_page", entity_id=page.db_id,
                     order_id=order_id, field=page.title, old=old, new=page.body, note=note, commit=False)


def _moved_note(old: str, new: str, who: str = "", *extra: str) -> str:
    """「从待确认改成已确认；二选一不要「…」；姓名（账号）」（没变就是「仍是待确认」）。
    不用箭头：这一格在「更改记录」里上屏，箭头是铁律 5 禁的象形字符。"""
    was, now = STATUS_ZH.get(old, old), STATUS_ZH.get(new, new)
    head = f"仍是{now}" if old == new else f"从{was}改成{now}"
    return "；".join(s for s in (head, *extra, who) if s)


def _takes_effect(pages) -> str:
    """生效那半句：收件规则不进提示词，生效在收件箱那一边（文件头「说法跟着换」）。"""
    pages = list(pages)
    inbox = any(is_inbox_page(p) for p in pages)
    other = not pages or any(not is_inbox_page(p) for p in pages)
    if inbox and other:
        return "下一次装配与下一轮收件核对开始生效"
    return "下一轮收件核对开始生效" if inbox else "下一次装配开始生效"


def _proposed_tail(conn, pages) -> str:
    """收件规则驳回 / 关掉 / 删掉之后接在结果后面的那一句：它是从哪一单交的、那一单是不是还标着这一单不算缺
    （2026-10-04 评审第 12 条：审核的人的判断要回得到提议的那一单，`bll/inbox/answers.proposed_said`）。
    在提交之后调（只读）。不是收件规则、对不上哪一单、读不出都回空串——不许把驳回本身拦下来。"""
    inbox = [p for p in pages or [] if p is not None and p.db_id is not None and is_inbox_page(p)]
    if not inbox:
        return ""
    try:
        from bll.inbox import answers

        return answers.proposed_said(conn, inbox)
    except Exception:  # noqa: BLE001
        _LOG.warning("收件规则是从哪一单交的没说成", exc_info=True)
        return ""


def _live_inbox_rules(conn) -> list[Page]:
    """收件箱真拿来判缺的那几条：公司共享、已确认、「适用」是收件核对（强转成「都适用」的不用，同 `policy.load`）。
    在调用方的事务里读：二选一刚关掉的那一条已经不在里面。"""
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE kind = ? AND owner = '' AND status = 'confirmed'"
                        " AND feature = ?", (RULE_KIND, INBOX_FEATURE)).fetchall()
    return [p for p in map(row_to_page, rows) if is_inbox_rule(p)]


def _opposed(conn, cands: list[Page]) -> tuple[dict, list]:
    """确认之前看一眼（文件头「确认时再核一遍」）：(候选编号 → 和它说法相反的已确认收件规则, 这一批里互相说法相反的几对)。
    判据是 `policy.review_conflicts` 的「矛盾」：同一项同一范围说法相反，或同样具体、可能套在同一单上而说法相反。"""
    from bll.inbox import policy

    ids = {p.db_id for p in cands}
    live = [p for p in _live_inbox_rules(conn) if p.db_id not in ids]
    # 已关掉的再确认也要查：review_conflicts 只看待确认 / 已确认的那几行
    probe = [replace(p, status="pending") for p in cands]
    by_id = {p.id: p for p in probe + live}
    mine = {p.id for p in probe}
    against: dict = {}
    pairs: list = []
    for c in policy.review_conflicts(probe, live):
        a, b = by_id.get(c.new_id), by_id.get(c.old_id)
        if c.kind != _OPPOSED_KIND or a is None or b is None or not ({a.id, b.id} & mine):
            continue
        if a.id in mine and b.id in mine:
            pairs.append((a, b))
        else:
            cand, other = (a, b) if a.id in mine else (b, a)
            against.setdefault(cand.db_id, []).append(other)
    return against, pairs


def _opposed_said(page: Page, others: list[Page]) -> str:
    """「「收件：封胶算缺」（编号 9）和已确认的「收件：封胶不算缺」（编号 3）说法相反，这一条没确认」（不带句号）。"""
    names = "、".join(_named(o) for o in sorted(others, key=lambda o: int(o.db_id)))
    return f"{_named(page)}和已确认的{names}说法相反，这一条没确认"


def _groups(pairs) -> list[list[Page]]:
    """几对互相说法相反的 → 连成几组（每组按编号排）。"""
    groups: list[dict] = []
    for a, b in pairs:
        merged = {a.db_id: a, b.db_id: b}
        for g in [g for g in groups if a.db_id in g or b.db_id in g]:
            merged.update(g)
            groups.remove(g)
        groups.append(merged)
    return [sorted(g.values(), key=lambda p: int(p.db_id)) for g in sorted(groups, key=min)]


def _inbox_confirm_gate(conn, plan: dict, renames: dict) -> tuple[dict, dict, list[str]]:
    """确认收件规则之前再核一遍（文件头「确认时再核一遍」）：开关、句式、「适用」，再看和已确认的收件规则说法相反没有。
    `plan` / `renames` 是版本那道闸放行之后的，拦下的从两份里拿掉。返回 (plan, renames, 要说的话)。
    不是收件规则的、本来就已确认的原样放行。"""
    want = [i for i, to in plan.items() if to == "confirmed"]
    if not want:
        return plan, renames, []
    from bll.inbox import policy

    cands = sorted((p for p in _pages_of(conn, want) if p.status != "confirmed" and policy.looks_inbox(p)),
                   key=lambda p: int(p.db_id))
    notes: list[str] = []
    held: set = set()
    ready: list[Page] = []
    for p in cands:
        problems = policy.write_problems(p)
        if problems:
            held.add(p.db_id)
            notes.append(f"{_named(p)}没确认：{_joined(problems)}。")
        else:
            ready.append(p)
    if ready:
        against, pairs = _opposed(conn, ready)
        for p in ready:
            if against.get(p.db_id):
                held.add(p.db_id)
                notes.append(_opposed_said(p, against[p.db_id]) + "。")
        for group in _groups([(a, b) for a, b in pairs if a.db_id not in held and b.db_id not in held]):
            held.update(p.db_id for p in group)
            notes.append("和".join(_named(p) for p in group) + "都没确认：这几条说法相反，这一次一起选了。")
    if not held:
        return plan, renames, notes
    return ({i: to for i, to in plan.items() if i not in held},
            {i: s for i, s in renames.items() if i not in held}, notes)


def _inbox_hold(conn, page: Page) -> str:
    """二选一留下的这一条收件规则现在能不能确认：能就回空串，不能回那半句（不带句号）。不是收件规则的回空串。"""
    from bll.inbox import policy

    if not policy.looks_inbox(page):
        return ""
    problems = policy.write_problems(page)
    if problems:
        return f"{_named(page)}没确认：{_joined(problems)}"
    against, _pairs = _opposed(conn, [page])
    return _opposed_said(page, against[page.db_id]) if against.get(page.db_id) else ""


def add_page(conn, page: Page, *, updated_by: str = "", order_id: int | None = None) -> tuple[bool, str]:
    """新增一页。键不合法如实说；同 owner 下 slug 撞了自动补后缀。

    权限（2026-09-29）：新增为「待确认」人人可（提议）；直接存成「已确认」要「审核确认」，没有就降成待确认；
    存成「已关掉」（把一页随程序发的页关掉）要「维护知识库」（规矩要「维护 AI 规则」），没有就不存。
    自己的个人页不拦。收件规则另过一道（文件头「收件规则」），一律存成待确认。
    `order_id`：从哪一单交上来的（收件箱里交收件规则时给），记进 change_log 那一笔，那一单的更改记录里看得见。
    """
    from bll.auth import caps

    note = ""
    if page.status == "confirmed" and _denied(caps.KB_REVIEW, [page.owner]):
        page.status, note = "pending", "没有「审核确认」权限，已作为待确认的提议记下；"
    elif page.status == "hidden":
        why = _denied_all(_edit_caps([page.kind]), [page.owner])
        if why:
            return False, f"{why}，这一页没有关掉。"
        # 一行「已关掉」只有落在原来那个 slug 上才盖得住文件里那一页（2026-10-04）：那个位置已经有一行时，
        # 原先 unique_slug 会补个 -2 另存一行——那一行什么都盖不住，界面却说「已关掉」
        try:
            slot = _slot_row(conn, page.owner, str(page.slug or "").strip() or slugify(page.title))
        except Exception as exc:  # noqa: BLE001
            return False, _trouble(exc, "没存进公司库")
        if slot is not None:
            return False, _slot_taken_said(page, slot)
    ok, said, _db_failed = _add_page(conn, page, updated_by, order_id=order_id)
    return ok, (note + said) if ok else said


def _slot_taken_said(page: Page, slot: Page) -> str:
    """要关掉文件里那一页，而它那个位置上已经有一行库里的：照那一行的状态说。"""
    if slot.status == "hidden":
        return f"「{page.title}」本来就关着。"
    if slot.status == "pending":
        return f"「{page.title}」没关：同一个位置上已经有一条待确认的改法{_named(slot)}。"
    return f"「{page.title}」没关：它现在已经被{_named(slot)}盖住了。"


def add_file_edit(conn, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """改文件里的那一条（随程序发的 / 本机文件）：另存一条同 slug 的库里那一行，确认之后盖住它（`add_page`）。

    **那个位置上已经有一行库里的就不存**（2026-10-04 复核）：待确认的库行不再把同 slug 的文件行藏掉之后，文件那一行
    一直摆在表里，人再点它改一遍，原先撞名补成 -2 另存一条——知识页两条都能确认、两种写法一起进提示词，规则则平白
    多出一对「同一条规则的两个版本」。那一行是谁照它的状态说（改它要改库里那一行），不替人覆盖它：它可能是别人交的提议。
    知识库页签与对话里改随包规则（`skill_update`）同一道。"""
    slug = str(page.slug or "").strip() or slugify(page.title)
    try:
        slot = _slot_row(conn, page.owner, slug)
    except Exception as exc:  # noqa: BLE001
        return False, _trouble(exc, "没存进公司库")
    if slot is not None:
        if slot.status == "pending":
            return False, f"「{page.title}」没存：同一个位置上已经有一条待确认的改法{_named(slot)}。"
        if slot.status == "hidden":
            return False, f"「{page.title}」没存：它已经被{_named(slot)}关掉了。"
        return False, f"「{page.title}」没存：它现在已经被{_named(slot)}盖住了。"
    page.slug = slug
    return add_page(conn, page, updated_by=updated_by)


def _add_page(conn, page: Page, updated_by: str, *, order_id: int | None = None) -> tuple[bool, str, bool]:
    """`add_page` 的内核：多返回一格「是不是库那边的错」。整批导入靠它分清「这一页键不合法、跳过」
    和「表没建 / 没权限 / 库断了，后面每一页都一样」——后者要停下来照实说，不许数成「跳过 N 页」。
    收件规则过写入口那一道（`_inbox_problems`），命中词补成那个记号，一律存成待确认，记一笔 change_log。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad), False
    problems = _inbox_problems(page)
    if problems:
        return False, f"没存：{_joined(problems)}。", False
    inbox = is_inbox_page(page)
    note = ""
    if own_rule(page) and page.status == "pending":
        page.status = "confirmed"           # 我自己的规则不用审核（`own_rule`）
    if inbox:
        page.match_terms = (INBOX_SENTINEL,)
        if page.status == "confirmed":
            # 确认只走 set_status / resolve_conflict 那一条路：那里有确认闸（说法相反的不确认）
            page.status, note = "pending", "收件规则存成了待确认（确认时程序再核一遍）；"
    try:
        slug = unique_slug(conn, page.owner, page.slug or slugify(page.title))
        now = clock.now_str()
        cur = conn.execute(
            f"INSERT INTO {TABLE}(slug, owner, feature, layout, stage, doc_kind, customer,"
            " match_terms, kind, title, body, priority, status, source_ref, heading_path,"
            " file_id, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (slug, page.owner, page.feature, page.layout, page.stage, page.doc_kind,
             page.customer, join_terms(page.match_terms), page.kind, page.title, page.body,
             int(page.priority), page.status, page.source_ref, page.heading_path,
             page.file_id, now, updated_by))
        new_id = int(cur.lastrowid)
        if inbox:
            _record_inbox(conn, "add", replace(page, db_id=new_id, slug=slug), order_id=order_id,
                          note="；".join(s for s in (f"状态：{STATUS_ZH.get(page.status, page.status)}",
                                                     updated_by) if s))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没存进公司库"), True
    page.db_id = new_id
    page.id = f"db:{page.db_id}"
    page.slug = slug
    said = f"已记下「{page.title}」（编号 {page.db_id}，状态：{STATUS_ZH.get(page.status, page.status)}）"
    if page.status == "pending":
        said += "，确认之前不会拿来判缺。" if inbox else "，确认之前不会发给 AI。"
    return True, note + said, False


def update_page(conn, page_id: int, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """改一页（整页覆盖）。改完**退回 pending**。收件规则过写入口那一道（按库里这一行的归属核——归属那一格
    UPDATE 不改），改前、改后的正文各留一份进 change_log（改之前或改之后是收件规则都记）。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad)
    try:
        row = conn.execute(f"SELECT * FROM {TABLE} WHERE id = ?", (page_id,)).fetchone()
        if row is None:
            return False, f"没有编号为 {page_id} 的页。"
        old = row_to_page(row)
        owner = old.owner
        # 改公司共享的页要「维护知识库」，规矩要「维护 AI 规则」；把一页改成别的类型，新旧两类的权限都要
        why = _denied_all(_edit_caps({old.kind, page.kind}), [owner])
        if why:
            return False, f"{why}，这一页没有改。"
        problems = _inbox_problems(replace(page, owner=owner))
        if problems:
            return False, f"没存：{_joined(problems)}。"
        inbox = is_inbox_page(page)
        if inbox:
            page.match_terms = (INBOX_SENTINEL,)
        # 我自己的规则改过照样直接生效（`own_rule`，2026-10-08）；别的一律退回待确认
        mine = own_rule(replace(page, owner=owner))
        new_status = "confirmed" if mine else "pending"
        slug = unique_slug(conn, owner, page.slug or slugify(page.title), exclude_id=page_id)
        conn.execute(
            f"UPDATE {TABLE} SET slug = ?, feature = ?, layout = ?, stage = ?, doc_kind = ?,"
            " customer = ?, match_terms = ?, kind = ?, title = ?, body = ?, priority = ?,"
            " status = ?, source_ref = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (slug, page.feature, page.layout, page.stage, page.doc_kind, page.customer,
             join_terms(page.match_terms), page.kind, page.title, page.body, int(page.priority),
             new_status, page.source_ref, clock.now_str(), updated_by, page_id))
        page.status = new_status
        if inbox or is_inbox_page(old):
            renamed = f"原标题「{old.title}」" if old.title != page.title else ""
            _record_inbox(conn, "edit", replace(page, db_id=page_id, slug=slug), old=old.body,
                          note=_moved_note(old.status, "pending", updated_by, renamed))
        if old.status == "confirmed" and is_rule(page) and not owner:
            # 已确认的 S-数字 改过就退回待确认：S 上压着一行「已关掉」的就换位落回 S（`_settle_home`，2026-10-04 复核）
            from bll.knowledge import versions

            _settle_home(conn, replace(page, db_id=page_id, slug=slug, owner=owner), versions.shipped_titles())
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return False, MISSING_SAID
        return False, _trouble(exc, "没存进公司库")
    use = "拿来判缺" if inbox else "发给 AI"
    if mine:
        return True, f"已修改第 {page_id} 页（我自己的规则，改完直接生效）。"
    return True, f"已修改第 {page_id} 页，并退回「待确认」——改过的内容要重新确认才会{use}。"


def set_status(conn, ids: list[int], status: str, *, updated_by: str = "",
               with_shipped: bool = False) -> str:
    """确认 / 关掉 / 退回待确认。

    确认过「同一条规则的几个版本」那道闸（`_confirm_gate`）；关掉过「会不会连带关掉随包那一条」那道闸
    （`_hide_gate`，`with_shipped=True` 才连随包那一条一起关）。见文件头「确认与二选一的结构性修补」。
    确认收件规则再过一道（`_inbox_confirm_gate`：开关、句式、「适用」、和已确认的说法相反没有）；
    收件规则的每一次状态变化记一笔 change_log。见文件头「收件规则」。"""
    if not ids:
        return "没有选中任何页。"
    if status not in STATUS_ZH:
        return f"状态只能是 {'/'.join(STATUS_ZH)}，收到的是「{status}」。"
    from bll.auth import caps

    notes: list[str] = []
    try:
        # 确认要「审核确认」，关掉 / 退回待确认要「维护知识库」（规矩要「维护 AI 规则」）；自己的个人页不拦
        owners, kinds = _rows_of(conn, ids)
        need = [caps.KB_REVIEW] if status == "confirmed" else _edit_caps(kinds)
        why = _denied_all(need, owners)
        if why:
            return f"{why}，没有改。"
        before = {p.db_id: p for p in _pages_of(conn, ids)}
        plan = {int(i): status for i in ids}            # 编号 → 改成什么（闸门拦下的不在里面）
        renames: dict[int, str] = {}
        moves: list[tuple[int, str]] = []                # (编号, 挪进哪个位置)：状态改完之后挪（`_move_home`）
        if status == "confirmed":
            plan, renames, notes = _confirm_gate(conn, ids)
            plan, renames, held = _inbox_confirm_gate(conn, plan, renames)
            notes += held
        elif status == "hidden":
            plan, moves, notes = _hide_gate(conn, ids, with_shipped)
        else:
            moves, notes = _pending_moves(conn, list(before.values()))
        now = clock.now_str()
        if plan:
            conn.executemany(
                f"UPDATE {TABLE} SET status = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                [(to, now, updated_by, i) for i, to in plan.items()])
        for i, slug in list(renames.items()) + list(moves):
            _move_home(conn, i, slug)
        for i, to in plan.items():
            p = before.get(i)
            if p is not None and p.status != to and is_inbox_page(p):
                _record_inbox(conn, to, p, note=_moved_note(p.status, to, updated_by))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没改成")
    done = sum(1 for to in plan.values() if to == status)
    verb = {"confirmed": "已确认", "hidden": "已关掉", "pending": "已退回待确认"}[status]
    moved = [before[i] for i, to in plan.items() if to == status and i in before]
    tail = f"，{_takes_effect(moved)}。" if status != "pending" else "。"
    head = f"{verb} {done} 页{tail}" if done else ""
    came_from = _proposed_tail(conn, moved) if status == "hidden" else ""
    return " ".join(s for s in [head, came_from, *notes] if s) or f"{verb} 0 页。"


def confirm_now(conn, page_id: int, *, updated_by: str = "") -> tuple[bool, str]:
    """存完当场确认一条（2026-10-05 格式页「转换规则」小窗：有「审核确认」的人在那里存一条就生效）。

    **只走 `set_status` 那一条路**：权限、「同一条规则的几个版本」那道闸（`_confirm_gate`）、收件规则那道闸照拦，
    拦下来那一句原样交回去（「「X」（编号 N）没确认：…」）。返回 (这一条现在是不是已确认, 那一句)。
    确认之后再读一遍状态，不靠解析那句话判成没成。"""
    said = set_status(conn, [int(page_id)], "confirmed", updated_by=updated_by)
    try:
        row = conn.execute(f"SELECT status FROM {TABLE} WHERE id = ?", (int(page_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("公司知识：确认之后读状态没成：%s: %s", type(exc).__name__, exc)
        return False, said
    return (row is not None and str(row["status"] or "") == "confirmed"), said


def _versions_said(page: Page, others: list[Page], root: str, shipped) -> str:
    """「它和别的版本」那半句：随包那一组点名随程序发的那一条（原话照修补清单）。"""
    from bll.knowledge import versions

    names = "、".join(f"「{o.title}」{versions.tag(o)}" for o in others)
    of = versions.relation(root, shipped)
    if of:
        return f"{of}还有另一个改法{names}"
    return f"它还有另一个版本{names}"


def _confirm_gate(conn, ids: list[int]) -> tuple[dict[int, str], dict[int, str], list[str]]:
    """确认之前过一道「同一条规则的几个版本」（判据 `versions.same_rule`）。
    返回 (编号 → 改成已确认, 编号 → 改回的 slug, 要说的话)。

    - 同一组里还有另一个待确认或已确认的版本：不确认，点名是哪一条；
    - 同一批选了同一组的两条（都待确认）：两条都不确认；
    - 确认 S-数字（或公司库那一组的 X-数字）而基名空着、或基名上只压着一行「已关掉」的：slug 改回基名
      （后一种换位，`_move_home`），接替随包那条 / 原来那条。
    找不到的编号、不是规则的、本来就已确认的照旧放行（前两种原样交给 UPDATE，没权限 / 表没建由它照实说）。"""
    from bll.knowledge import versions

    targets = {p.db_id: p for p in _pages_of(conn, ids)}
    rules = [p for p in targets.values() if is_rule(p)]
    shipped = versions.shipped_titles() if rules else {}
    pool = _rule_rows(conn, {p.owner for p in rules}) if rules else []
    batch = {int(i) for i in ids}
    plan: dict[int, str] = {}
    renames: dict[int, str] = {}
    notes: list[str] = []
    told: set[frozenset] = set()
    claimed: set[tuple[str, str]] = set()
    for i in [int(x) for x in ids]:
        t = targets.get(i)
        if t is None or not is_rule(t) or t.status == "confirmed":
            plan[i] = "confirmed"
            continue
        others = versions.versions_of(t, pool, shipped)
        if others:
            root = versions.same_rule(t, others[0], shipped)
            together = [o for o in others if o.db_id in batch and o.status == "pending"]
            if together:
                key = frozenset([t.db_id] + [o.db_id for o in together])
                if key not in told:
                    told.add(key)
                    names = "和".join(_named(p) for p in sorted([t, *together], key=lambda p: p.db_id))
                    of = versions.relation(root, shipped)
                    what = f"都是{of}的改法" if of else "是同一条规则的几个版本"
                    notes.append(f"{names}都没确认：这几条{what}，这一次一起选了。")
                continue
            notes.append(f"{_named(t)}没确认：{_versions_said(t, others, root, shipped)}。")
            continue
        plan[i] = "confirmed"
        home = versions.home_slug(t, shipped)
        if home and (t.owner, home) not in claimed:
            # 基名空着，或者上面压着一行「已关掉」的（换位，`_move_home`）：落回基名，才盖得住随包那一条
            slot = _slot_row(conn, t.owner, home)
            if slot is None or slot.status == "hidden":
                renames[i] = home
                claimed.add((t.owner, home))
        root = versions.shipped_root(t, shipped)
        if root:
            notes.append(f"{_named(t)}接替了随程序发的「{shipped.get(root, root)}」。")
    return plan, renames, notes


def _hide_gate(conn, ids: list[int], with_shipped: bool) -> tuple[dict[int, str], list[tuple[int, str]], list[str]]:
    """关掉之前过一道「会不会连带关掉随包那一条」：`sources.merge` 遇到已关掉的行，会把同 slug 的随包页一起弹掉。
    返回 (编号 → 改成什么, 状态改完之后要挪的 (编号, 位置), 要说的话)。

    落在随包那个 slug（S）上的行：
    - 待确认：不关，照实说会连带关掉谁（它本来就没生效，关它只会把随包那条关掉）；
    - 已确认的随包改法：缺省「退回随程序发的」= 改回待确认（不删：退回待确认还能再确认回来，删了正文就没了）；
      **同一条还有另一个版本也已确认**（老客户端两条一起确认过，2026-10-04 复核）：退回的话随包原条会和那一条一起
      生效——这时照关这一条，那一条换位落回 S 接着盖住随包那条；
    - `with_shipped=True`：照关，并说随包那条也跟着关掉了。
    不在 S 上的改法（S-数字，二选一 / 老客户端留下的）：随包那条是不是生效看 S 上是谁（2026-10-04 复核：原先按 slug
    精确认随包标题，S-数字 一律直接关掉，S 上压着一行已关掉的时这一条规矩整条从提示词里消失）——
    S 上还有一个已确认的版本就照关；缺省「退回随程序发的」= 退回待确认，S 空着或只压着一行已关掉的就换位落回 S；
    `with_shipped` 时 S 空着就挪进 S 关着（盖住随包那条），S 上已经关着就照关。
    找不到的编号原样交给 UPDATE（没权限 / 表没建由它照实说）。"""
    from bll.knowledge import versions

    found = {p.db_id: p for p in _pages_of(conn, ids)}
    shipped = versions.shipped_titles(rules_only=False) if found else {}
    batch = {int(x) for x in ids}
    owners = {p.owner for p in found.values() if is_rule(p)}
    pool = _rule_rows(conn, owners) if owners else []
    plan: dict[int, str] = {}
    moves: list[tuple[int, str]] = []
    notes: list[str] = []
    for i in [int(x) for x in ids]:
        p = found.get(i)
        root = (versions.shipped_root(p, shipped) or (p.slug if p.slug in shipped else "")) if p is not None else ""
        title = shipped.get(root) if root else None
        if p is None or not title or p.status == "hidden":
            plan[i] = "hidden"
            continue
        if p.slug == root:
            others = [o for o in versions.versions_of(p, pool, shipped)
                      if o.status == "confirmed" and o.db_id not in batch] if p.status == "confirmed" else []
            if others:
                plan[i] = "hidden"
                moves.append((others[0].db_id, root))
                notes.append(f"同一条规则的另一个版本{_named(others[0])}接着生效。")
            elif with_shipped:
                plan[i] = "hidden"
                notes.append(f"随程序发的「{title}」也跟着关掉了（能恢复）。")
            elif p.status == "pending":
                notes.append(f"{_named(p)}是待确认的提议，和随程序发的「{title}」同名，"
                             f"关掉它会连「{title}」一起关掉，这一条没关。")
            else:
                plan[i] = "pending"
                notes.append(f"{_named(p)}退回了待确认，随程序发的「{title}」重新生效。")
            continue
        slot = _slot_row(conn, p.owner, root)
        state = plan.get(slot.db_id, slot.status) if slot is not None else ""
        if p.status == "pending" or state == "confirmed":
            # 待确认的 S-数字 关掉碰不到随包那一条；S 上还有一个已确认的版本盖着随包那一条，这一条关掉就是了
            plan[i] = "hidden"
            continue
        covered = state == "hidden"
        if with_shipped:
            plan[i] = "hidden"
            if slot is None:
                moves.append((p.db_id, root))            # 挪进 S、关着：盖住随包那一条
                notes.append(f"随程序发的「{title}」也跟着关掉了（能恢复）。")
            elif covered:
                notes.append(f"随程序发的「{title}」本来就关着。")
            else:
                notes.append(f"随程序发的「{title}」没关：同一个位置上已经有一条待确认的改法{_named(slot)}。")
            continue
        plan[i] = "pending"
        if slot is None or covered:
            moves.append((p.db_id, root))
        # 说「重新」还是「照旧」按动手之前 S 上是谁：同一批里一起退回的那一条原先也盖着随包那条
        was_covered = slot is not None and slot.status in ("confirmed", "hidden")
        notes.append(f"{_named(p)}退回了待确认，随程序发的「{title}」{'重新' if was_covered else '照旧'}生效。")
    return plan, moves, notes


def _pending_moves(conn, pages) -> tuple[list[tuple[int, str]], list[str]]:
    """退回待确认之前看一眼：已确认的 S-数字（随包规则 S 的改法）退回待确认时，S 上压着一行「已关掉」的
    （老客户端二选一留下的残局）就换位落回 S——不然这一条一退，S 上那一行接着压着随包原条，这一条规矩整条从
    提示词里消失（2026-10-04 复核）。返回 (要挪的, 要说的话)。"""
    from bll.knowledge import versions

    rules = [p for p in pages if is_rule(p) and not p.owner and p.status == "confirmed"]
    if not rules:
        return [], []
    shipped = versions.shipped_titles()
    moves: list[tuple[int, str]] = []
    notes: list[str] = []
    for p in rules:
        root = versions.shipped_root(p, shipped)
        if not root or p.slug == root:
            continue
        slot = _slot_row(conn, p.owner, root)
        if slot is not None and slot.status == "hidden":
            moves.append((p.db_id, root))
            notes.append(f"随程序发的「{shipped[root]}」重新生效。")
    return moves, notes


def _settle_home(conn, page: Page, shipped) -> None:
    """改过、退回待确认的 S-数字：S 上压着一行「已关掉」的就换位落回 S（同 `_pending_moves`，改一条的那一路用）。
    在调用方的事务里。"""
    from bll.knowledge import versions

    if not is_rule(page) or page.owner or page.db_id is None:
        return
    root = versions.shipped_root(page, shipped)
    if not root or page.slug == root:
        return
    slot = _slot_row(conn, page.owner, root)
    if slot is not None and slot.status == "hidden":
        _move_home(conn, page.db_id, root)


def delete_pages(conn, ids: list[int], *, updated_by: str = "") -> str:
    """删页。公司共享的页要「维护知识库」、规矩要「维护 AI 规则」；自己的个人页不拦。
    删掉的里面有待确认的规则提议，同一事务里记驳回（`_record_reject`）；已生效 / 已关掉的收件规则记一笔删除。"""
    if not ids:
        return "没有选中任何页。"
    try:
        owners, kinds = _rows_of(conn, ids)
        why = _denied_all(_edit_caps(kinds), owners)
        if why:
            return f"{why}，没有删。"
        gone = _pages_of(conn, ids)
        for p in gone:
            if is_rule(p) and p.status == "pending":
                _record_reject(conn, p, updated_by)
            elif is_inbox_page(p):
                _record_inbox(conn, "delete", p, note="；".join(
                    s for s in (f"删掉时{STATUS_ZH.get(p.status, p.status)}", updated_by) if s))
        conn.executemany(f"DELETE FROM {TABLE} WHERE id = ?", [(i,) for i in ids])
        healed = _heal_after_delete(conn, gone)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没删成")
    return " ".join(s for s in [f"已删除 {len(ids)} 页。", *healed, _proposed_tail(conn, gone)] if s)


def _heal_after_delete(conn, gone) -> list[str]:
    """删掉之后，随包规则 S 那一组按库里现在的样子落一遍（2026-10-04 复核，审计复现过的两条残局）：
    - S 上空着或只压着一行「已关掉」的、同一组还有一个已确认的 S-数字：它落回 S（换位）接着盖住随包那条——
      不挪的话，删掉 S 上那一行已关掉的之后随包原条和它一起发给模型，程序与 AI 都查不出来；
    - 没有了，而删掉的正是一条已确认的 S-数字、S 上压着一行「已关掉」的（老客户端二选一留下的：那一行是靠它才
      「替」着随包那条的）：那一行挪开，随包那条重新生效——不挪的话这一条规矩整条从提示词里消失。
    在调用方的事务里（DELETE 之后）；回要说的话。"""
    from bll.knowledge import versions

    rules = [p for p in gone if is_rule(p) and not p.owner]
    if not rules:
        return []
    shipped = versions.shipped_titles()
    groups: dict[str, list[Page]] = {}
    for p in rules:
        root = versions.shipped_root(p, shipped)
        if root:
            groups.setdefault(root, []).append(p)
    notes: list[str] = []
    for root, deleted in groups.items():
        slot = _slot_row(conn, "", root)
        if slot is not None and slot.status != "hidden":
            continue                                   # S 上有一条在用的版本，它本来就盖着随包那条
        title = shipped.get(root, root)
        live = sorted((o for o in _rule_rows(conn, [""]) if o.status == "confirmed" and o.slug != root
                       and versions.shipped_root(o, shipped) == root), key=lambda o: int(o.db_id))
        if live:
            if _move_home(conn, live[0].db_id, root):
                notes.append(f"同一条规则的另一个版本{_named(live[0])}接着盖住随程序发的「{title}」。")
        elif slot is not None and any(p.status == "confirmed" and p.slug != root for p in deleted):
            _move_off(conn, slot)
            notes.append(f"随程序发的「{title}」重新生效。")
    return notes


def reject_pending(conn, ids: list[int], *, updated_by: str = "") -> str:
    """驳回待确认的规则提议（2026-10-04 用户拍板：只有「审核确认」的人能驳回，**只限待确认的**；
    已生效的规则关掉、删除仍要「维护 AI 规则」）。驳回 = 删掉这条提议，同一事务里记一笔驳回（正文留在 change_log；
    原先别的电脑迁移时按它跳过，迁移 2026-10-05 删了）。不是待确认的、不是规则的说一句、不动。返回一句话。"""
    if not ids:
        return "没有选中任何页。"
    from bll.auth import caps

    try:
        owners, _kinds = _rows_of(conn, ids)
        why = _denied(caps.KB_REVIEW, owners)
        if why:
            return f"{why}，没有驳回。"
        found = {p.db_id: p for p in _pages_of(conn, ids)}
        picked: list[Page] = []
        notes: list[str] = []
        for i in [int(x) for x in ids]:
            p = found.get(i)
            if p is None:
                notes.append(f"编号 {i} 已经不在了。")
            elif not is_rule(p):
                notes.append(f"{_named(p)}不是 AI 规则，没有动。")
            elif p.status != "pending":
                notes.append(f"{_named(p)}不是待确认的提议（{STATUS_ZH.get(p.status, p.status)}），没有动。")
            else:
                picked.append(p)
        for p in picked:
            _record_reject(conn, p, updated_by)
        healed: list[str] = []
        if picked:
            conn.executemany(f"DELETE FROM {TABLE} WHERE id = ?", [(p.db_id,) for p in picked])
            healed = _heal_after_delete(conn, picked)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没驳回成")
    head = ""
    if picked:
        head = f"驳回了 {len(picked)} 条提议：" + "、".join(f"「{p.title}」" for p in picked) + "。"
    return " ".join(s for s in [head, *healed, _proposed_tail(conn, picked), *notes] if s)


def _fresh(conn, page: Page) -> tuple[Page | None, bool]:
    """二选一的两条按库里**现在**的样子算（界面上那一份可能是几分钟前读的：别人刚确认了它，
    这边照旧当待确认去删，删掉的就是一条已经生效的规则）。返回 (页, 是不是已经不在了)。文件里的页原样回。"""
    if page.db_id is None:
        return page, False
    got = _pages_of(conn, [int(page.db_id)])
    return (got[0], False) if got else (None, True)


def resolve_conflict(conn, keep: Page, drop: Page, *, updated_by: str = "",
                     confirm_keep: bool = True) -> tuple[bool, str]:
    """两条冲突的规则二选一（2026-09-30，冲突由 AI 按意思查出来、`bll/knowledge/conflicts.py`；
    2026-10-04 起还有程序查出来的「同一条规则的两个版本」）。

    **要「审核确认」权限**——二选一就是审核。先处理不要的那条，再处理留下的那条，一个事务：
    - 不要的那条是待确认的提议就**驳回**（删掉、记一笔驳回），是已经生效的规则就**关掉**（改成「已关掉」，能恢复）；
    - 不要的那条在文件里（随程序发的 / 本机文件）：在它的 slug 上放一行「已关掉」盖住它。那个位置已经被库里一行占着时
      **不再补插**——那一行待确认就不改、点名它；已关掉就不用再关；已确认就把它改成已关掉。
      留下的那条正是它的改法（S-数字）、位置又空着时不放遮盖行，留下的那条改回 S 自己就盖住了；
    - **留下的是文件里那一条**（2026-10-04 复核）：它的位置上不许再压着一行「已关掉」的——不要的那条已确认、正好
      占着同一个位置（页签上那一份是旧的：别人刚确认了它），原先改成已关掉就连同随包那条一起弹掉，人点的是「留它」、
      它反而被关了；现在关掉的那一行挪开（撞名补 -数字），压着它的别的已关掉的行一样挪开；
    - **留下的是自己的个人规则、不要的是公司共享的、已经生效的**（随包的 / 库里已确认的，2026-10-04 复核）：
      只对这个人关掉——在他自己名下放一行「已关掉」（`sources.merge`：个人的已关掉行只对他自己弹掉公司那一页），
      原先关的是全公司那一条，别的人那里这一条规矩整条没了；不要的那条是待确认的公司提议照旧驳回（那是审核）；
    - 留下的那条落回基名（S-数字 → S，`_move_home`）：基名空着就改名，**基名上压着一行「已关掉」的**（多半就是
      刚关掉的那一条）就换位——原先只在基名空着时才改，不要的那条已确认时留下的那条停在 S-数字 上，那一行已关掉的
      从此是唯一把随包原条挡在外面的东西，之后谁删掉 / 退回它，两种写法一起发给模型；
    - 留下的那条待确认、`confirm_keep` 为真时确认它——同一组里还有别的版本就不确认、点名是哪一条；
      留下的是收件规则，再过一遍收件规则的确认闸（`_inbox_hold`：开关、句式、和已确认的说法相反没有）。
      `confirm_keep=False`（界面上：它在这一批结果里还和别的有冲突）只处理不要的那条，留下的那条照旧待确认。
    随程序发的那一条最后落到了哪儿，按库里**现在**（这个事务里）的样子说，不按打算说。
    **方向闸**（文件头「收件规则」）：留下的是收件规则、不要的那条不是——拒，一个字不改。
    任何一步出错先回滚。返回 (改没改成, 一句话)。
    """
    from bll.auth import caps
    from bll.knowledge import versions

    why = _denied(caps.KB_REVIEW, [keep.owner, drop.owner])
    if why:
        return False, f"{why}，没有改。"
    try:
        keep_p, keep_gone = _fresh(conn, keep)
        drop_p, drop_gone = _fresh(conn, drop)
        if keep_gone or drop_gone:
            gone = keep if keep_gone else drop
            return False, f"{_named(gone)}已经不在了，没有改。"
        if is_inbox_page(keep_p) and not is_inbox_page(drop_p):
            return False, (f"没有改：「{keep_p.title}」是收件规则，只管 AI收件箱里算不算缺，"
                           f"管不着「{drop_p.title}」。")
        shipped = versions.shipped_titles()
        now = clock.now_str()
        changed = False
        keep_said: list[str] = []
        drop_said: list[str] = []
        tail: list[str] = []
        same_slot = (keep_p.owner, keep_p.slug) == (drop_p.owner, drop_p.slug)
        # 留下的那条正是文件里那条的改法（S-数字 对 S）：它确认之后改回 S 自己就盖住，不另放遮盖行
        replaces = (drop_p.db_id is None and not same_slot and keep_p.db_id is not None
                    and versions.shipped_root(keep_p, shipped) == drop_p.slug)
        # 留下的是自己的个人规则、不要的是公司共享的、已经生效的：只对这个人关掉（见上）
        personal = bool(keep_p.owner) and not drop_p.owner and drop_p.status != "pending"
        drop_was, keep_was = drop_p.status, keep_p.status
        slot_hidden_now = False
        # 这一对牵涉到的那一条文件里的规则，与它那个位置（公司共享的）动手之前是谁：说「重新 / 照旧生效」用
        filed = drop_p if drop_p.db_id is None else keep_p if keep_p.db_id is None else None
        if filed is not None:
            root, title, word = filed.slug, filed.title, _filed_word(filed)
        else:
            root = versions.shipped_root(keep_p, shipped) or versions.shipped_root(drop_p, shipped)
            title, word = shipped.get(root, ""), "随程序发的"
        before = _slot_row(conn, "", root) if root and not personal else None
        covered_before = before is not None and before.status in ("confirmed", "hidden")
        keep_filed_here = keep_p.db_id is None and same_slot     # 留的是文件里那条，不要的那条占着它的位置

        # 一、不要的那一条
        if drop_p.db_id is not None:
            if drop_was == "pending":
                _record_reject(conn, drop_p, updated_by)
                conn.execute(f"DELETE FROM {TABLE} WHERE id = ?", (drop_p.db_id,))
                drop_said.append(f"驳回了「{drop_p.title}」这条提议")
                changed = True
            elif personal:
                done, said_one = _personal_cover(conn, keep_p.owner, drop_p, f"「{drop_p.title}」", now, updated_by)
                drop_said.append(said_one)
                changed = changed or done
            elif drop_was == "confirmed":
                conn.execute(f"UPDATE {TABLE} SET status = 'hidden', updated_at = ?, updated_by = ? WHERE id = ?",
                             (now, updated_by, drop_p.db_id))
                if is_inbox_page(drop_p):
                    _record_inbox(conn, "hidden", drop_p, note=_moved_note(
                        "confirmed", "hidden", updated_by, f"二选一留下「{keep_p.title}」"))
                if keep_filed_here:
                    _move_off(conn, drop_p)                 # 关掉的这一行不许再压着留下的那一条
                drop_said.append(f"关掉了「{drop_p.title}」（能恢复）")
                changed = True
            else:
                drop_said.append(f"「{drop_p.title}」本来就关着")
                if keep_filed_here:
                    _move_off(conn, drop_p)
                    changed = True
        elif not same_slot:
            if personal:
                done, said_one = _personal_cover(conn, keep_p.owner, drop_p, f"{word}「{drop_p.title}」",
                                                 now, updated_by)
                drop_said.append(said_one)
                changed = changed or done
            else:
                slot = _slot_row(conn, drop_p.owner, drop_p.slug)
                if slot is not None and slot.status == "pending":
                    _rollback(conn)
                    return False, f"没改成：{word}「{drop_p.title}」还有一个待确认的改法{_named(slot)}。"
                if slot is None and not replaces:
                    _insert_cover(conn, drop_p, drop_p.owner, f"二选一时关掉 {drop_p.id}", now, updated_by)
                    drop_said.append(f"关掉了{word}「{drop_p.title}」（能恢复）")
                    changed = True
                elif slot is not None and slot.status == "hidden":
                    drop_said.append(f"{word}「{drop_p.title}」本来就关着")
                elif slot is not None:
                    conn.execute(f"UPDATE {TABLE} SET status = 'hidden', updated_at = ?, updated_by = ? WHERE id = ?",
                                 (now, updated_by, slot.db_id))
                    drop_said.append(f"关掉了{_named(slot)}（能恢复）")
                    slot_hidden_now = changed = True

        # 二、留下的那一条
        keep_now = keep_was
        if keep_p.db_id is not None:
            home = versions.home_slug(keep_p, shipped)
            if home and _move_home(conn, keep_p.db_id, home):
                keep_p.slug = home
                changed = True
            if keep_was == "pending" and confirm_keep:
                others = versions.versions_of(keep_p, _rule_rows(conn, [keep_p.owner]), shipped)
                # 收件规则那一道按这个事务里的样子看：刚关掉的那一条已经不算「已确认」
                hold = "" if others else _inbox_hold(conn, keep_p)
                if others:
                    root_of = versions.same_rule(keep_p, others[0], shipped)
                    keep_said.append(f"{_named(keep_p)}没确认：{_versions_said(keep_p, others, root_of, shipped)}")
                elif hold:
                    keep_said.append(hold)
                else:
                    conn.execute(f"UPDATE {TABLE} SET status = 'confirmed', updated_at = ?, updated_by = ?"
                                 " WHERE id = ?", (now, updated_by, keep_p.db_id))
                    if is_inbox_page(keep_p):
                        _record_inbox(conn, "confirmed", keep_p, note=_moved_note(
                            "pending", "confirmed", updated_by, f"二选一不要「{drop_p.title}」"))
                    keep_now = "confirmed"
                    changed = True
                    keep_said.append(f"已确认「{keep_p.title}」")
            elif keep_was != "pending":
                keep_said.append(f"留下「{keep_p.title}」")
        else:
            keep_said.append(f"留下「{keep_p.title}」")
            # 留的是文件里那条：它的位置上还压着一行「已关掉」的（别的版本、遮盖行）一样挪开——人点的就是「留它」
            slot = _slot_row(conn, keep_p.owner, keep_p.slug)
            if slot is not None and slot.status == "hidden":
                _move_off(conn, slot)
                changed = True

        # 三、文件里那一条最后落到了哪儿：按库里现在（这个事务里）的样子说，不按打算说（个人那一种上面已经说了）
        if root and title and not personal:
            final = _slot_row(conn, "", root)
            name = f"{word}「{title}」"
            if final is None or final.status == "pending":
                tail.append(f"{name}{'重新' if covered_before else '照旧'}生效")
            elif final.status == "confirmed":
                if final.db_id == keep_p.db_id:
                    took_over = keep_now == "confirmed" and keep_was == "pending" and filed is not drop_p
                    tail.append(f"它接替了{name}" if took_over else f"{name}被它盖住了")
                else:
                    tail.append(f"{name}被{_named(final)}盖住了")
            elif final.db_id is not None and final.db_id == drop_p.db_id and drop_was == "confirmed":
                tail.append(f"{word}同名「{title}」也跟着关掉了（能恢复）")
            elif slot_hidden_now:
                tail.append(f"{name}也跟着关掉了（能恢复）")

        said = "；".join(keep_said + drop_said + tail)
        if not changed:
            _rollback(conn)
            return False, (said + "。") if said else "没改成。"
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return False, MISSING_SAID
        return False, _trouble(exc, "没改成")
    # 不要的那条是收件规则、真被驳回 / 关掉了：它是从哪一单交的（评审第 12 条）
    came_from = _proposed_tail(conn, [drop_p]) if drop_was in ("pending", "confirmed") and not personal else ""
    return True, f"{said}。{_takes_effect([keep_p, drop_p])}。{came_from}"


def _insert_cover(conn, page: Page, owner: str, source_ref: str, now: str, updated_by: str) -> None:
    """在 (owner, page.slug) 上放一行「已关掉」盖住 `page`（随包的那一页、或公司共享的那一行）。在调用方的事务里。"""
    conn.execute(
        f"INSERT INTO {TABLE}(slug, owner, feature, layout, stage, doc_kind, customer,"
        " match_terms, kind, title, body, priority, status, source_ref, heading_path,"
        " file_id, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (page.slug, owner or "", page.feature, page.layout, page.stage, page.doc_kind,
         page.customer, join_terms(page.match_terms), page.kind, page.title, page.body,
         int(page.priority or 2), "hidden", source_ref, page.heading_path,
         page.file_id, now, updated_by))


def _personal_cover(conn, owner: str, page: Page, name: str, now: str, updated_by: str) -> tuple[bool, str]:
    """二选一留下的是 `owner` 自己的个人规则、不要的那一条是公司共享的：只在他自己名下关掉那一条
    （`sources.merge`：个人的「已关掉」行只对他自己弹掉同 slug 的公司那一页）。回 (放了没有, 那半句)。"""
    slot = _slot_row(conn, owner, page.slug)
    if slot is None:
        _insert_cover(conn, page, owner, f"二选一时只对 {owner} 关掉 {page.id}", now, updated_by)
        return True, f"{name}只对 {owner} 自己关掉了（能恢复），别的人照旧用它"
    if slot.status == "hidden":
        return False, f"{name}对 {owner} 本来就关着"
    return False, f"{name}对 {owner} 没关成：{owner} 自己的{_named(slot)}占着同一个位置"


def import_pages(conn, pages: list[Page], *, owner: str = "", status: str = "pending",
                 updated_by: str = "") -> tuple[int, int, str]:
    """整批放进库里（导入别人给的文件 / 第二期切页）。返回 (存进几页, 跳过几页, 一句话)。

    同 owner 下已有同 slug 的页**不覆盖**，跳过并计数——别人给的文件里可能装着一份你已经改过的页。

    权限（2026-09-29）：往公司共享里整批导要「维护知识库」（里面有规矩还要「维护 AI 规则」），没有就一页不导；
    导成「已确认」还要「审核确认」，没有就整批降成待确认。导进自己的个人页不拦。
    收件规则过写入口那一道（`_add_page`）；没存进去的，说出第一页没存的原因（开关关着时那一句就是事实）——
    原先只数成「键不合法」，人会去翻文件找哪一格写错了。
    """
    from bll.auth import caps

    why = _denied_all(_edit_caps([p.kind for p in pages]), [owner])
    if why:
        return 0, len(pages), f"{why}，一页都没有导。"
    note = ""
    if status == "confirmed" and _denied(caps.KB_REVIEW, [owner]):
        status, note = "pending", "没有「审核确认」权限，都作为待确认的提议导入；"
    kept = skipped = 0
    inbox_said = ""
    for page in pages:
        page.owner = owner
        page.status = status
        try:
            dup = conn.execute(f"SELECT id FROM {TABLE} WHERE owner = ? AND slug = ?",
                               (owner, page.slug)).fetchone()
        except Exception as exc:  # noqa: BLE001
            if is_missing_table(exc):
                return 0, len(pages), MISSING_SAID
            return kept, len(pages) - kept, _trouble(exc, "导入中断")
        if dup is not None:
            skipped += 1
            continue
        ok, said_one, db_failed = _add_page(conn, page, updated_by)
        if db_failed:
            # 0.9.0 放行审：原先把这句扔掉、数成「跳过（已有同名的页，或键不合法）」，没授权时人会去翻文件找重名
            head = f"存进 {kept} 页之后停下了：" if kept else ""
            return kept, len(pages) - kept, head + said_one
        if ok:
            kept += 1
        else:
            skipped += 1
            if not inbox_said and _looks_inbox(page):
                inbox_said = said_one
    said = f"{note}存进 {kept} 页"
    if skipped:
        said += f"，跳过 {skipped} 页（已有同名的页，或键不合法）"
    if inbox_said:
        said += f"；收件规则那几页{inbox_said.rstrip('。')}"
    if status == "pending" and kept:
        said += "；都是「待确认」，确认之前不会发给 AI"
    return kept, skipped, said + "。"
