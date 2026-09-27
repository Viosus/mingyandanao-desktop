"""`knowledge_pages` 表的唯一写入口（界面与 AI 工具共用，SQL 不许散到别处）。

范式照 `bll/skills/store.py`：函数返回 (是否变更, 中文人话)。三态同一套：
``pending`` 不进提示词；``confirmed`` 进；``hidden`` 只用来关掉一页随包的内容
（随包文件在应用里删不了）。改过的页**退回 pending**——改过的内容没人看过，
不能顶着「已确认」的名义继续约束 AI。

**表可能还没建**（共库上 `erpf_app` 没有建表权，`doc_rules` 那张拖了六天）：每个函数都兜住
1146 / no such table，返回的那句话点名表名与《装机与部署》那一节，别的错原样报出去
（照 `bll/formats/rules_store._missing_table` 的口径，只认这一种）。
"""

from __future__ import annotations

from bll import clock
from bll.knowledge.model import (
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
MISSING_SAID = ("公司库里还没有存公司知识的那张表（erpf_knowledge_pages），所以这些页现在只在"
                "这台机器上。请管理员照《装机与部署》里「公司库上要建的可选表」那一节做"
                "（要建表并且授权，缺一不可）。")

_COLUMNS = ("id", "slug", "owner", "feature", "layout", "stage", "doc_kind", "customer",
            "match_terms", "kind", "title", "body", "priority", "status", "source_ref",
            "heading_path", "file_id", "created_at", "updated_at", "updated_by")


def is_missing_table(exc: Exception) -> bool:
    """这个错是不是「那张表还没建」。**只认这一种**——别的错要原样报出去。"""
    said = str(exc).lower()
    return (TABLE in said
            and ("no such table" in said or "doesn't exist" in said or "1146" in said))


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
    page.kind = str(get("kind") or "rule")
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
        return [], f"从公司库读知识页没成（{exc.__class__.__name__}）。"
    return [row_to_page(r) for r in rows], ""


def list_pages(conn, *, owner: str | None = None, status: str = "", feature: str = "",
               layout: str = "", kind: str = "", keyword: str = "",
               limit: int = 500) -> tuple[list[Page], str]:
    """界面列表用。`owner=None` = 公司共享的 + 所有人的（管理视角）；传字串 = 公司的 + 这个人的。
    待确认排最前，其次新的在前（照话术库页的排序惯例）。"""
    sql = f"SELECT * FROM {TABLE} WHERE 1=1"
    params: list = []
    if owner is not None:
        sql += " AND (owner = '' OR owner = ?)"
        params.append(owner)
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
        return [], f"从公司库读知识页没成（{exc.__class__.__name__}）。"
    return [row_to_page(r) for r in rows], ""


def add_page(conn, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """新增一页。键不合法如实说；同 owner 下 slug 撞了自动补后缀。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad)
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
        if is_missing_table(exc):
            return False, MISSING_SAID
        return False, f"没存进公司库（{exc.__class__.__name__}）。"
    page.db_id = int(cur.lastrowid)
    page.id = f"db:{page.db_id}"
    page.slug = slug
    said = f"已记下「{page.title}」（编号 {page.db_id}，状态：{STATUS_ZH.get(page.status, page.status)}）"
    if page.status == "pending":
        said += "。在这里确认之后才会开始发给 AI。"
    return True, said


def update_page(conn, page_id: int, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """改一页（整页覆盖）。改完**退回 pending**。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad)
    try:
        row = conn.execute(f"SELECT id, owner FROM {TABLE} WHERE id = ?", (page_id,)).fetchone()
        if row is None:
            return False, f"没有编号为 {page_id} 的页。"
        owner = str(row["owner"] or "")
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
        return False, f"没存进公司库（{exc.__class__.__name__}）。"
    return True, f"已修改第 {page_id} 页，并退回「待确认」——改过的内容要重新确认才会发给 AI。"


def set_status(conn, ids: list[int], status: str, *, updated_by: str = "") -> str:
    """确认 / 关掉 / 退回待确认。"""
    if not ids:
        return "没有选中任何页。"
    if status not in STATUS_ZH:
        return f"状态只能是 {'/'.join(STATUS_ZH)}，收到的是「{status}」。"
    try:
        conn.executemany(
            f"UPDATE {TABLE} SET status = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            [(status, clock.now_str(), updated_by, i) for i in ids])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return MISSING_SAID
        return f"没改成（{exc.__class__.__name__}）。"
    verb = {"confirmed": "已确认", "hidden": "已关掉", "pending": "已退回待确认"}[status]
    tail = "，下一次装配开始生效。" if status != "pending" else "。"
    return f"{verb} {len(ids)} 页{tail}"


def delete_pages(conn, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何页。"
    try:
        conn.executemany(f"DELETE FROM {TABLE} WHERE id = ?", [(i,) for i in ids])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return MISSING_SAID
        return f"没删成（{exc.__class__.__name__}）。"
    return f"已删除 {len(ids)} 页。"


def promote_rule_entry(section_key: str, label: str, text: str) -> str:
    """规则窗「升为公司规矩」：把个人转换规矩里的一条复制成一页**公司共享**的知识页（待确认）。

    个人那份一个字不动（09-20「绑定用户」拍板保留）。节名就是版式：`common` → 都适用，
    其余照搬；`feature` 恒为转格式。自己连库、自己关，返回一句给人看的话。
    """
    from bll.store import db

    key = (section_key or "").strip()
    page = Page(slug=slugify(label), title=(label or "").strip()[:80] or "（无题）",
                body=(text or "").strip(), feature="format",
                layout="any" if key in ("", "common") else key,
                kind="rule", priority=2, owner="", status="pending", source="db",
                source_ref=f"从个人转换规矩 {key or 'common'} 一节升上来")
    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001 - 连不上库如实说（DbUnavailable 自带中文）
        return f"没升上去：{exc}"
    try:
        who = ""
        try:
            from bll.formats.rules_store import current_owner

            who = current_owner().label
        except Exception:  # noqa: BLE001
            pass
        ok, said = add_page(conn, page, updated_by=who)
        if ok:
            said = ("已复制成一页公司共享的知识页（待确认）——到知识库的「公司知识」页确认之后"
                    "才会发给 AI；这一份个人规矩不动。" + said)
        return said
    finally:
        conn.close()


def import_pages(conn, pages: list[Page], *, owner: str = "", status: str = "pending",
                 updated_by: str = "") -> tuple[int, int, str]:
    """整批放进库里（导入别人给的文件 / 第二期切页）。返回 (存进几页, 跳过几页, 一句话)。

    同 owner 下已有同 slug 的页**不覆盖**，跳过并计数——别人给的文件里可能装着一份你已经改过的页。
    """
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
            return kept, len(pages) - kept, f"导入中断（{exc.__class__.__name__}）。"
        if dup is not None:
            skipped += 1
            continue
        ok, _said = add_page(conn, page, updated_by=updated_by)
        if ok:
            kept += 1
        else:
            skipped += 1
    said = f"存进 {kept} 页"
    if skipped:
        said += f"，跳过 {skipped} 页（已有同名的页，或键不合法）"
    if status == "pending" and kept:
        said += "；都是「待确认」，在这里确认之后才会发给 AI"
    return kept, skipped, said + "。"
