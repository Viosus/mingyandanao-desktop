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
"""

from __future__ import annotations

import logging

from bll import clock
from bll.knowledge.model import (
    RULE_KIND,
    STATUS_ZH,
    Page,
    join_terms,
    normalize,
    slugify,
    split_terms,
    validate_keys,
)

TABLE = "knowledge_pages"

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


def add_page(conn, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """新增一页。键不合法如实说；同 owner 下 slug 撞了自动补后缀。

    权限（2026-09-29）：新增为「待确认」人人可（提议）；直接存成「已确认」要「审核确认」，没有就降成待确认；
    存成「已关掉」（把一页随程序发的页关掉）要「维护知识库」（规矩要「维护 AI 规则」），没有就不存。
    自己的个人页不拦。
    """
    from bll.auth import caps

    note = ""
    if page.status == "confirmed" and _denied(caps.KB_REVIEW, [page.owner]):
        page.status, note = "pending", "没有「审核确认」权限，已作为待确认的提议记下；"
    elif page.status == "hidden":
        why = _denied_all(_edit_caps([page.kind]), [page.owner])
        if why:
            return False, f"{why}，这一页没有关掉。"
    ok, said, _db_failed = _add_page(conn, page, updated_by)
    return ok, (note + said) if ok else said


def _add_page(conn, page: Page, updated_by: str) -> tuple[bool, str, bool]:
    """`add_page` 的内核：多返回一格「是不是库那边的错」。整批导入靠它分清「这一页键不合法、跳过」
    和「表没建 / 没权限 / 库断了，后面每一页都一样」——后者要停下来照实说，不许数成「跳过 N 页」。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad), False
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
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        return False, _trouble(exc, "没存进公司库"), True
    page.db_id = int(cur.lastrowid)
    page.id = f"db:{page.db_id}"
    page.slug = slug
    said = f"已记下「{page.title}」（编号 {page.db_id}，状态：{STATUS_ZH.get(page.status, page.status)}）"
    if page.status == "pending":
        said += "，确认之前不会发给 AI。"
    return True, said, False


def update_page(conn, page_id: int, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """改一页（整页覆盖）。改完**退回 pending**。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad)
    try:
        row = conn.execute(f"SELECT id, owner, kind FROM {TABLE} WHERE id = ?", (page_id,)).fetchone()
        if row is None:
            return False, f"没有编号为 {page_id} 的页。"
        owner = str(row["owner"] or "")
        # 改公司共享的页要「维护知识库」，规矩要「维护 AI 规则」；把一页改成别的类型，新旧两类的权限都要
        why = _denied_all(_edit_caps({str(row["kind"] or ""), page.kind}), [owner])
        if why:
            return False, f"{why}，这一页没有改。"
        slug = unique_slug(conn, owner, page.slug or slugify(page.title), exclude_id=page_id)
        conn.execute(
            f"UPDATE {TABLE} SET slug = ?, feature = ?, layout = ?, stage = ?, doc_kind = ?,"
            " customer = ?, match_terms = ?, kind = ?, title = ?, body = ?, priority = ?,"
            " status = 'pending', source_ref = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (slug, page.feature, page.layout, page.stage, page.doc_kind, page.customer,
             join_terms(page.match_terms), page.kind, page.title, page.body, int(page.priority),
             page.source_ref, clock.now_str(), updated_by, page_id))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return False, MISSING_SAID
        return False, _trouble(exc, "没存进公司库")
    return True, f"已修改第 {page_id} 页，并退回「待确认」——改过的内容要重新确认才会发给 AI。"


def set_status(conn, ids: list[int], status: str, *, updated_by: str = "") -> str:
    """确认 / 关掉 / 退回待确认。"""
    if not ids:
        return "没有选中任何页。"
    if status not in STATUS_ZH:
        return f"状态只能是 {'/'.join(STATUS_ZH)}，收到的是「{status}」。"
    from bll.auth import caps

    try:
        # 确认要「审核确认」，关掉 / 退回待确认要「维护知识库」（规矩要「维护 AI 规则」）；自己的个人页不拦
        owners, kinds = _rows_of(conn, ids)
        need = [caps.KB_REVIEW] if status == "confirmed" else _edit_caps(kinds)
        why = _denied_all(need, owners)
        if why:
            return f"{why}，没有改。"
        conn.executemany(
            f"UPDATE {TABLE} SET status = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            [(status, clock.now_str(), updated_by, i) for i in ids])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没改成")
    verb = {"confirmed": "已确认", "hidden": "已关掉", "pending": "已退回待确认"}[status]
    tail = "，下一次装配开始生效。" if status != "pending" else "。"
    return f"{verb} {len(ids)} 页{tail}"


def delete_pages(conn, ids: list[int]) -> str:
    """删页。公司共享的页要「维护知识库」、规矩要「维护 AI 规则」；自己的个人页不拦。"""
    if not ids:
        return "没有选中任何页。"
    try:
        owners, kinds = _rows_of(conn, ids)
        why = _denied_all(_edit_caps(kinds), owners)
        if why:
            return f"{why}，没有删。"
        conn.executemany(f"DELETE FROM {TABLE} WHERE id = ?", [(i,) for i in ids])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没删成")
    return f"已删除 {len(ids)} 页。"


def resolve_conflict(conn, keep: Page, drop: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """两条冲突的规则二选一（2026-09-30，冲突由 AI 按意思查出来、`bll/knowledge/conflicts.py`）。

    **要「审核确认」权限**——二选一就是审核：留下的那条是待确认的就确认它；不要的那条是待确认的提议就
    **驳回**（删掉这条提议），是已经生效的规则就**关掉**（公司库里的改成「已关掉」、文件里的另存一行同 slug 的
    「已关掉」盖住它，都能恢复）。留下的那条和不要的那条同 slug 时（新提议本来就是要盖住随包那条），
    确认新的就已经盖住了，不另外关。返回 (成没成, 一句话)。
    """
    from bll.auth import caps

    why = _denied(caps.KB_REVIEW, [keep.owner, drop.owner])
    if why:
        return False, f"{why}，没有改。"
    try:
        now = clock.now_str()
        said: list[str] = []
        if keep.db_id is not None and keep.status == "pending":
            conn.execute(f"UPDATE {TABLE} SET status = 'confirmed', updated_at = ?, updated_by = ? WHERE id = ?",
                         (now, updated_by, keep.db_id))
            said.append(f"已确认「{keep.title}」")
        else:
            said.append(f"留下「{keep.title}」")
        same_slot = (keep.owner, keep.slug) == (drop.owner, drop.slug)
        if drop.db_id is not None and drop.status == "pending":
            conn.execute(f"DELETE FROM {TABLE} WHERE id = ?", (drop.db_id,))
            said.append(f"驳回了「{drop.title}」这条提议")
        elif drop.db_id is not None:
            conn.execute(f"UPDATE {TABLE} SET status = 'hidden', updated_at = ?, updated_by = ? WHERE id = ?",
                         (now, updated_by, drop.db_id))
            said.append(f"关掉了「{drop.title}」（能恢复）")
        elif same_slot:
            said.append(f"随程序发的「{drop.title}」被它盖住了")
        else:
            conn.execute(
                f"INSERT INTO {TABLE}(slug, owner, feature, layout, stage, doc_kind, customer,"
                " match_terms, kind, title, body, priority, status, source_ref, heading_path,"
                " file_id, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (drop.slug, drop.owner, drop.feature, drop.layout, drop.stage, drop.doc_kind,
                 drop.customer, join_terms(drop.match_terms), drop.kind, drop.title, drop.body,
                 int(drop.priority or 2), "hidden", f"二选一时关掉 {drop.id}", drop.heading_path,
                 drop.file_id, now, updated_by))
            said.append(f"关掉了随程序发的「{drop.title}」（能恢复）")
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return False, MISSING_SAID
        return False, _trouble(exc, "没改成")
    return True, "；".join(said) + "。下一次装配开始生效。"


def import_pages(conn, pages: list[Page], *, owner: str = "", status: str = "pending",
                 updated_by: str = "") -> tuple[int, int, str]:
    """整批放进库里（导入别人给的文件 / 第二期切页）。返回 (存进几页, 跳过几页, 一句话)。

    同 owner 下已有同 slug 的页**不覆盖**，跳过并计数——别人给的文件里可能装着一份你已经改过的页。

    权限（2026-09-29）：往公司共享里整批导要「维护知识库」（里面有规矩还要「维护 AI 规则」），没有就一页不导；
    导成「已确认」还要「审核确认」，没有就整批降成待确认。导进自己的个人页不拦。
    """
    from bll.auth import caps

    why = _denied_all(_edit_caps([p.kind for p in pages]), [owner])
    if why:
        return 0, len(pages), f"{why}，一页都没有导。"
    note = ""
    if status == "confirmed" and _denied(caps.KB_REVIEW, [owner]):
        status, note = "pending", "没有「审核确认」权限，都作为待确认的提议导入；"
    kept = skipped = 0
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
    said = f"{note}存进 {kept} 页"
    if skipped:
        said += f"，跳过 {skipped} 页（已有同名的页，或键不合法）"
    if status == "pending" and kept:
        said += "；都是「待确认」，确认之前不会发给 AI"
    return kept, skipped, said + "。"
