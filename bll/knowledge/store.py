"""`knowledge_pages` 表的唯一写入口：公司知识（客户档案 / 案例 / 制度文档 / 参考资料）、用户记忆、画像
（界面与 AI 工具共用，SQL 不许散到别处）。函数返回 (是否变更, 中文人话)。

三态：``pending`` 不进提示词；``confirmed`` 进；``hidden`` 只用来关掉一页随包的内容（随包文件在应用里删不了）。
改过的页**退回 pending**——改过的内容没人看过，不能顶着「已确认」的名义继续约束 AI。

**AI 规则不在这张表里了**（2026-10-09 规则中心）：规则（含收件规则）全在 `bll/rules/`——一条规则一个身份、
按版本只增不改，确认、驳回、二选一、收件规则那几道闸都在 `bll/rules/store.py`。原先这里那一大套
「同一条规则的几个版本」「落回基名」「二选一」「收件规则确认闸」随规则一起搬走了（它们都是当初没有版本表才绕的路）。
这张表里还留着的旧规则行（公司库搬家之后、管理员删旧行之前，老版本客户端也还在写）**一行都不读、不改**：
写入口碰到规则一律不存（`RULE_ELSEWHERE_SAID`），碰到带收件规则记号的页也不存（`policy.write_problems`：
开关关着说那一句事实，开着说「收件规则的「类型」只能是规矩」）——那种页在这里既不会被收件箱读到，也不该发给 AI。

**表可能还没建**（共库上 `erpf_app` 没有建表权，锦绣前程那一套 2026-09-29 才由管理员建上）：
每个函数都兜住 1146 / no such table，返回的那句话点名表名，只认这一种。**没有这张表的权限**（1142）另说一句，
而且**不断言表已经建了**：MySQL 先查权限再开表，对一张不存在又没授过权的表同样回 1142（0.9.0 放行审的复核实测口径）。
读与写各自带上「什么没成」，读的时候不许说「没存进去」。别的错只说没成；异常类名与原文只进日志（铁律 6）。
2026-10-15 用户「检查所有页面上的提醒文字，全删」：结果后面原先接的「确认之前不会发给 AI」「改过的内容要重新确认才会
发给 AI」「下一次装配开始生效」都删了。

权限（2026-09-29，`bll/auth/caps.py`）：新增为「待确认」人人可（提议）；直接存成「已确认」要「审核确认」，没有就降成
待确认；改 / 关掉 / 删 / 导入要「维护知识库」；确认要「审核确认」。**自己的个人页不拦**（用户记忆、个人知识页）。

2026-11-08 知识库原件与分类（计划见代码地图 18 号文档）：分类（文件夹、标签）**一个字都不写这张表**，在 `classify.py`
那两张可选表里；这里只多了挂原件的那一格 `set_file`（只改 `file_id`，状态与「最后改的人」不动）、按编号补查
`pages_by_ids`（关键词按标签命中的那几页）、补原件认法要的 `find_by_source_like` / `find_by_slug` / `find_by_file`，
`denied` / `pages_of` 公开给那两个模块用，`delete_pages` 收尾清掉删掉那几页的分类行。

关掉会连带关掉随包那一页（`sources.merge` 遇到已关掉的行，把同 slug 的随包页一起弹掉，`_hide_gate`）：
待确认、又和随包同 slug 的行**不关**（它本来就没生效，关它只会把随包那一页关掉）；已确认的随包改法缺省
「退回随程序发的」= 改回待确认（不删：退回待确认还能再确认回来）；`with_shipped=True` 才连随包那一页一起关。
"""

from __future__ import annotations

import logging

from bll import clock
from bll.knowledge.model import (
    MEMORY_KIND,
    RULE_KIND,
    STATUS_ZH,
    Page,
    is_rule,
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
#: 2026-09-28 铁律 12：这一族的话只说结果与原因，不接下一步。
MISSING_SAID = ("公司库里还没有存公司知识的那张表（erpf_knowledge_pages），所以现在新写、改过的页都"
                "存不进去（知识文件里的页照常能看、能用）。")

#: 应用账号没有那张表的权限（1142）时说的那句。**不说「表已经建了」**（见文件头）；也不说「没存进去」——
#: 读的时候也会撞上它，「什么没成」由调用方那一格（`_trouble` 的 `what`）说
DENIED_SAID = ("应用账号没有公司库里存公司知识的那张表（erpf_knowledge_pages）的权限，可能是表还没建，"
               "也可能是建了没授权。")

#: 规则交到这里时那一句（2026-10-09 起规则只在规则中心）
RULE_ELSEWHERE_SAID = "没存：这是 AI 规则，规则存在规则中心，不在公司知识里。"

_LOG = logging.getLogger(__name__)


# ---------------------------------------------------------------- 出错时怎么说

def is_missing_table(exc: Exception) -> bool:
    """这个错是不是「那张表还没建」。**只认这一种**——别的错要原样报出去。"""
    said = str(exc).lower()
    return (TABLE in said
            and ("no such table" in said or "doesn't exist" in said or "1146" in said))


def is_denied(exc: Exception) -> bool:
    """这个错是不是「没有这张表的权限」（MySQL 1142 …command denied… for table 'erpf_knowledge_pages'）。"""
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


def _rollback(conn) -> None:
    """出错时先回滚：半截事务不许留在连接上（同一条连接之后可能还会被接着用，没提交的那半截会跟着下一次提交落库）。"""
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 回滚本身出错（连接已断 / 测试替身没有这个方法）就算了
        pass


# ---------------------------------------------------------------- 读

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
    返回 (页, 取不到的原因)。这张表里还留着的旧规则行一行都不读（规则在规则中心，读了就和搬过去的那一份重复）。"""
    try:
        rows = conn.execute(
            f"SELECT * FROM {TABLE} WHERE status IN ('confirmed', 'hidden') AND kind <> ?"
            " AND (owner = '' OR owner = ?) ORDER BY id", (RULE_KIND, owner or "")).fetchall()
    except Exception as exc:  # noqa: BLE001 - 表没建 / 库不通都不该让装配崩
        if is_missing_table(exc):
            return [], MISSING_SAID
        return [], _trouble(exc, "从公司库读知识页没成")
    return [row_to_page(r) for r in rows], ""


def list_pages(conn, *, owner: str | None = None, status: str = "", feature: str = "",
               layout: str = "", kind: str = "", keyword: str = "", rules: bool | None = None,
               limit: int = 500) -> tuple[list[Page], str]:
    """界面列表用。`owner=None` = 公司共享的 + 所有人的（管理视角）；传字串 = 公司的 + 这个人的。
    `rules=True` 回空（规则在规则中心，`bll.rules.store.list_pages`）；别的值都只列公司知识。
    待确认排最前，其次新的在前（照话术库页的排序惯例）。"""
    if rules is True:
        return [], ""
    sql = f"SELECT * FROM {TABLE} WHERE kind <> ?"
    params: list = [RULE_KIND]
    if owner is not None:
        sql += " AND (owner = '' OR owner = ?)"
        params.append(owner)
    if kind != MEMORY_KIND:
        # 「我的记忆」只在明说要它时列（2026-10-06）：「公司知识」页签与管理视角都不摆别人的记忆
        sql += " AND kind <> ?"
        params.append(MEMORY_KIND)
    if kind != "sample":
        # 规则样本同理（2026-10-16，`bll/rules/samples.py`）：几个文件编号的 JSON，不是公司知识
        sql += " AND kind <> ?"
        params.append("sample")
    for col, val in (("status", status), ("feature", feature), ("layout", layout), ("kind", kind)):
        if val:
            sql += f" AND {col} = ?"
            params.append(val)
    if keyword:
        sql += " AND (title LIKE ? OR body LIKE ? OR customer LIKE ? OR match_terms LIKE ?)"
        params += [f"%{keyword}%"] * 4
    sql += " ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception as exc:  # noqa: BLE001
        if is_missing_table(exc):
            return [], MISSING_SAID
        return [], _trouble(exc, "从公司库读知识页没成")
    return [row_to_page(r) for r in rows], ""


#: 一句 IN 里最多几个编号（老 SQLite 一句最多 999 个参数，后面还要拼别的条件）
_IN_CHUNK = 800


def pages_of(conn, ids: list[int]) -> list[Page]:
    """这几个编号现在在库里的样子（找不到的不在里面）。出错照抛（调用方各自兜）。
    2026-11-08 起公开（知识库分类与原件那两个模块要用），每批至多 800 个编号。"""
    want = list(dict.fromkeys(int(i) for i in ids))
    out: list[Page] = []
    for start in range(0, len(want), _IN_CHUNK):
        chunk = want[start:start + _IN_CHUNK]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(f"SELECT * FROM {TABLE} WHERE id IN ({marks})", chunk).fetchall()
        out += [row_to_page(r) for r in rows]
    return out


#: 老名字留着（模块里别处与注释里还在这么叫）
_pages_of = pages_of


def pages_by_ids(conn, ids, *, owner: str | None = None, status: str = "") -> tuple[list[Page], str]:
    """按编号补查几页（2026-11-08：列表按关键词查库只查标题正文，标签在另一张表里——关键词按标签命中的那几页
    由调用方拿 `classify.tag_hit_refs` 的编号到这里补查）。口径同 `list_pages`：`owner=None` = 所有人的，
    给了字串 = 公司的 + 这个人的；规则、用户记忆、规则样本不交；`status` 给了只交这一种。返回 (页, 读不出时那一句)。"""
    want = []
    for i in ids or ():
        try:
            want.append(int(i))
        except (TypeError, ValueError):
            continue
    want = list(dict.fromkeys(want))
    if not want:
        return [], ""
    out: list[Page] = []
    try:
        for start in range(0, len(want), _IN_CHUNK):
            chunk = want[start:start + _IN_CHUNK]
            marks = ",".join("?" * len(chunk))
            sql = f"SELECT * FROM {TABLE} WHERE id IN ({marks}) AND kind NOT IN (?, ?, ?)"
            params: list = [*chunk, RULE_KIND, MEMORY_KIND, "sample"]
            if owner is not None:
                sql += " AND (owner = '' OR owner = ?)"
                params.append(owner)
            if status:
                sql += " AND status = ?"
                params.append(status)
            out += [row_to_page(r) for r in conn.execute(sql, params).fetchall()]
    except Exception as exc:  # noqa: BLE001
        return [], _trouble(exc, "从公司库读知识页没成")
    out.sort(key=lambda p: (0 if p.status == "pending" else 1, -(p.db_id or 0)))
    return out, ""


def find_by_source_like(conn, owner: str, pattern: str) -> tuple[list[Page], str]:
    """来历按 LIKE 认的页（同一归属）：「拖进来的文件：%（内容指纹 X）」（换了名字的同一份内容）、「从文件导入：%」
    （2026-11-08 补原件的认法 ①③，`bll/knowledge/originals.match_existing`）。模式由调用方给、走参数（带参数的语句里
    不写字面量 %）；规则、用户记忆、规则样本不交。返回 (页, 读不出时那一句)。"""
    try:
        rows = conn.execute(f"SELECT * FROM {TABLE} WHERE owner = ? AND source_ref LIKE ? AND kind NOT IN (?, ?, ?)"
                            " ORDER BY id", (owner or "", str(pattern or ""), RULE_KIND, MEMORY_KIND, "sample")
                            ).fetchall()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return [], _trouble(exc, "从公司库读知识页没成")
    return [row_to_page(r) for r in rows], ""


def find_by_slug(conn, owner: str, slug: str) -> tuple[Page | None, str]:
    """(归属, slug) 那个位置上的那一页（补原件的认法 ④「同名同文」、找要点页用）。返回 (页或 None, 读不出时那一句)。"""
    try:
        return _slot_row(conn, owner, str(slug or "")), ""
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return None, _trouble(exc, "从公司库读知识页没成")


def _slot_row(conn, owner: str, slug: str) -> Page | None:
    """(归属, slug) 这个位置上现在是哪一行（一个位置最多一行，唯一索引管着）。"""
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE owner = ? AND slug = ?",
                       (owner or "", slug)).fetchone()
    return row_to_page(row) if row is not None else None


def find_by_source(conn, owner: str, source_ref: str) -> tuple[list[Page], str]:
    """来历整格等于 `source_ref` 的页（拖进「公司知识」的文件按内容认导没导过，`doc_digest`，2026-10-13）。
    返回 (页, 读不出时那一句)：表没建 / 没权限 / 库断了时页为空，那一句照 `_trouble` 说。"""
    try:
        rows = conn.execute(f"SELECT * FROM {TABLE} WHERE owner = ? AND source_ref = ?",
                            (owner or "", str(source_ref or ""))).fetchall()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return [], _trouble(exc, "从公司库读知识页没成")
    return [row_to_page(r) for r in rows], ""


def find_by_file(conn, owner: str, file_ids) -> tuple[list[Page], str]:
    """挂着这几行文件（`knowledge_pages.file_id`）的页（同一归属；2026-11-08 复核，补原件的认法 ② 认「页挂着的就是
    记着这份内容的那一行原件」——两张分类表没建时也认得出）。规则、用户记忆、规则样本不交；每批至多 800 个编号。
    返回 (页, 读不出时那一句)。"""
    want = []
    for i in file_ids or ():
        try:
            want.append(int(i))
        except (TypeError, ValueError):
            continue
    want = list(dict.fromkeys(want))
    if not want:
        return [], ""
    out: list[Page] = []
    try:
        for start in range(0, len(want), _IN_CHUNK):
            chunk = want[start:start + _IN_CHUNK]
            marks = ",".join("?" * len(chunk))
            rows = conn.execute(f"SELECT * FROM {TABLE} WHERE owner = ? AND file_id IN ({marks})"
                                " AND kind NOT IN (?, ?, ?) ORDER BY id",
                                (owner or "", *chunk, RULE_KIND, MEMORY_KIND, "sample")).fetchall()
            out += [row_to_page(r) for r in rows]
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return [], _trouble(exc, "从公司库读知识页没成")
    return out, ""


# ---------------------------------------------------------------- 是谁、能不能

def _me() -> str:
    try:
        from bll.knowledge.sources import current_owner_name

        return current_owner_name()
    except Exception:  # noqa: BLE001 - 认不出是谁就当谁都不是（闸门往紧的方向错）
        return ""


def denied(cap: str, owners) -> str:
    """维护权限的闸门（2026-09-29，`bll/auth/caps.py`）：公司共享的页（owner 为空）与别人的页要这一项，
    **自己的个人页不拦**——维护自己的东西不用人授权。返回拒绝的那句；空串 = 放行。
    2026-11-08 起公开（知识库分类、原件那两个模块按同一道闸判「改已有公司页的文件夹 / 标签 / 原件」）。"""
    from bll.auth import caps

    me = _me()
    owners = list(owners)
    if owners and all(o and o == me for o in owners):
        return ""
    ok, why = caps.check(cap)
    return "" if ok else why


#: 老名字留着（模块里别处与几处注释还在这么叫）
_denied = denied


def _edit_cap() -> str:
    from bll.auth import caps

    return caps.KB_EDIT


def _named(page: Page) -> str:
    """「「客户档案：冠鲁」（编号 8）」。"""
    return f"「{page.title}」（编号 {page.db_id}）"


def _joined(problems) -> str:
    """几条问题接成一句（不带句末的句号）。"""
    return "；".join(str(p).rstrip("。") for p in problems)


def _write_problems(page: Page) -> str:
    """写入口那一道：规则不收（在规则中心）；带着收件规则任一样记号的页不收（`policy.write_problems`）。
    回拒绝的那一句；空串 = 能存。"""
    if is_rule(page):
        return RULE_ELSEWHERE_SAID
    from bll.inbox import policy

    if not policy.looks_inbox(page):
        return ""
    return f"没存：{_joined(policy.write_problems(page))}。"


def _split_rules(conn, ids) -> tuple[list[Page], list[str]]:
    """这几个编号里挑出公司知识（库里现在的样子）；旧的规则行（搬家之后还留着的）一行不动、点名；
    已经不在的也点名。"""
    want = [int(i) for i in ids]
    found = {p.db_id: p for p in _pages_of(conn, want)}
    keep, notes = [], []
    for i in dict.fromkeys(want):
        p = found.get(i)
        if p is None:
            notes.append(f"没有编号为 {i} 的页。")
        elif is_rule(p):
            notes.append(f"{_named(p)}是 AI 规则，没动。")
        else:
            keep.append(p)
    return keep, notes


# ---------------------------------------------------------------- 写

def add_page(conn, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """新增一页。键不合法如实说；同 owner 下 slug 撞了自动补后缀。

    权限：新增为「待确认」人人可（提议）；直接存成「已确认」要「审核确认」，没有就降成待确认；
    存成「已关掉」（把一页随程序发的页关掉）要「维护知识库」，没有就不存。自己的个人页不拦。"""
    from bll.auth import caps

    note = ""
    if page.status == "confirmed" and _denied(caps.KB_REVIEW, [page.owner]):
        page.status, note = "pending", "没有「审核确认」权限，已作为待确认的提议记下；"
    elif page.status == "hidden":
        why = _denied(_edit_cap(), [page.owner])
        if why:
            return False, f"{why}，这一页没有关掉。"
        # 一行「已关掉」只有落在原来那个 slug 上才盖得住文件里那一页：那个位置已经有一行时，
        # unique_slug 会补个 -2 另存一行——那一行什么都盖不住，界面却说「已关掉」
        try:
            slot = _slot_row(conn, page.owner, str(page.slug or "").strip() or slugify(page.title))
        except Exception as exc:  # noqa: BLE001
            return False, _trouble(exc, "没存进公司库")
        if slot is not None:
            return False, _slot_taken_said(page, slot)
    ok, said, _db_failed = _add_page(conn, page, updated_by)
    return ok, (note + said) if ok else said


def _slot_taken_said(page: Page, slot: Page) -> str:
    """要关掉文件里那一页，而它那个位置上已经有一行库里的：照那一行的状态说。"""
    if slot.status == "hidden":
        return f"「{page.title}」本来就关着。"
    if slot.status == "pending":
        return f"「{page.title}」没关：同一个位置上已经有一页待确认的改法{_named(slot)}。"
    return f"「{page.title}」没关：它现在已经被{_named(slot)}盖住了。"


def add_file_edit(conn, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """改文件里的那一页（随程序发的 / 本机文件）：另存一页同 slug 的库里那一行，确认之后盖住它（`add_page`）。

    **那个位置上已经有一行库里的就不存**：文件那一行一直摆在表里，人再点它改一遍，撞名补成 -2 另存一页——
    两页都能确认、两种写法一起进提示词。那一行是谁照它的状态说（改它要改库里那一行），不替人覆盖它。"""
    slug = str(page.slug or "").strip() or slugify(page.title)
    try:
        slot = _slot_row(conn, page.owner, slug)
    except Exception as exc:  # noqa: BLE001
        return False, _trouble(exc, "没存进公司库")
    if slot is not None:
        if slot.status == "pending":
            return False, f"「{page.title}」没存：同一个位置上已经有一页待确认的改法{_named(slot)}。"
        if slot.status == "hidden":
            return False, f"「{page.title}」没存：它已经被{_named(slot)}关掉了。"
        return False, f"「{page.title}」没存：它现在已经被{_named(slot)}盖住了。"
    page.slug = slug
    return add_page(conn, page, updated_by=updated_by)


def _add_page(conn, page: Page, updated_by: str) -> tuple[bool, str, bool]:
    """`add_page` 的内核：多返回一格「是不是库那边的错」。整批导入靠它分清「这一页键不合法、跳过」
    和「表没建 / 没权限 / 库断了，后面每一页都一样」——后者要停下来照实说，不许数成「跳过 N 页」。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad), False
    refused = _write_problems(page)
    if refused:
        return False, refused, False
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
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没存进公司库"), True
    page.db_id = new_id
    page.id = f"db:{page.db_id}"
    page.slug = slug
    # 2026-10-15 用户「检查所有页面上的提醒文字，全删」：待确认时后面原先接「，确认之前不会发给 AI」，删了
    said = f"已记下「{page.title}」（编号 {page.db_id}，状态：{STATUS_ZH.get(page.status, page.status)}）。"
    return True, said, False


def update_page(conn, page_id: int, page: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """改一页（整页覆盖）。改完**退回 pending**。要「维护知识库」（自己的个人页不拦）。"""
    normalize(page)
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad)
    refused = _write_problems(page)
    if refused:
        return False, refused
    try:
        row = conn.execute(f"SELECT * FROM {TABLE} WHERE id = ?", (page_id,)).fetchone()
        if row is None:
            return False, f"没有编号为 {page_id} 的页。"
        old = row_to_page(row)
        if is_rule(old):
            return False, f"{_named(old)}是 AI 规则，没有改。"
        why = _denied(_edit_cap(), [old.owner])
        if why:
            return False, f"{why}，这一页没有改。"
        slug = unique_slug(conn, old.owner, page.slug or slugify(page.title), exclude_id=page_id)
        conn.execute(
            f"UPDATE {TABLE} SET slug = ?, feature = ?, layout = ?, stage = ?, doc_kind = ?,"
            " customer = ?, match_terms = ?, kind = ?, title = ?, body = ?, priority = ?,"
            " status = ?, source_ref = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (slug, page.feature, page.layout, page.stage, page.doc_kind, page.customer,
             join_terms(page.match_terms), page.kind, page.title, page.body, int(page.priority),
             "pending", page.source_ref, clock.now_str(), updated_by, page_id))
        page.status = "pending"
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return False, MISSING_SAID
        return False, _trouble(exc, "没存进公司库")
    return True, f"已修改第 {page_id} 页，并退回「待确认」。"


def _confirm_holds(pages: list[Page]) -> dict[int, str]:
    """确认之前再看一眼：老版本存进来的、带着收件规则记号的知识页不确认（它在这里管不着收件箱，也不该发给 AI）。"""
    from bll.inbox import policy

    holds: dict[int, str] = {}
    for p in pages:
        if p.status != "confirmed" and policy.looks_inbox(p):
            holds[p.db_id] = f"{_named(p)}没确认：{_joined(policy.write_problems(p))}。"
    return holds


def _hide_gate(conn, pages: list[Page], with_shipped: bool) -> tuple[dict[int, str], list[str]]:
    """关掉之前过一道「会不会连带关掉随包那一页」（文件头最后一段）。返回 (编号 → 改成什么, 要说的话)。"""
    from bll.knowledge.versions import shipped_titles

    shipped = shipped_titles(rules_only=False) if pages else {}
    plan: dict[int, str] = {}
    notes: list[str] = []
    for p in pages:
        title = shipped.get(p.slug) if not p.owner else None
        if not title or p.status == "hidden":
            plan[p.db_id] = "hidden"
        elif with_shipped:
            plan[p.db_id] = "hidden"
            notes.append(f"随程序发的「{title}」也跟着关掉了（能恢复）。")
        elif p.status == "pending":
            notes.append(f"{_named(p)}是待确认的改法，和随程序发的「{title}」同名，"
                         f"关掉它会连「{title}」一起关掉，这一页没关。")
        else:
            plan[p.db_id] = "pending"
            notes.append(f"{_named(p)}退回了待确认，随程序发的「{title}」重新生效。")
    return plan, notes


def set_status(conn, ids: list[int], status: str, *, updated_by: str = "",
               with_shipped: bool = False) -> str:
    """确认 / 关掉 / 退回待确认。确认要「审核确认」，关掉 / 退回待确认要「维护知识库」；自己的个人页不拦。
    关掉过「会不会连带关掉随包那一页」那道闸（`_hide_gate`，`with_shipped=True` 才连随包那一页一起关）。"""
    if not ids:
        return "没有选中任何页。"
    if status not in STATUS_ZH:
        return f"状态只能是 {'/'.join(STATUS_ZH)}，收到的是「{status}」。"
    from bll.auth import caps

    try:
        found, notes = _split_rules(conn, ids)
        owners = [p.owner for p in found] or [""]
        why = _denied(caps.KB_REVIEW if status == "confirmed" else _edit_cap(), owners)
        if why:
            return f"{why}，没有改。"
        if status == "confirmed":
            holds = _confirm_holds(found)
            plan = {p.db_id: "confirmed" for p in found if p.db_id not in holds}
            notes = list(holds.values()) + notes
        elif status == "hidden":
            plan, more = _hide_gate(conn, found, with_shipped)
            notes = more + notes
        else:
            plan = {p.db_id: "pending" for p in found}
        if plan:
            now = clock.now_str()
            conn.executemany(
                f"UPDATE {TABLE} SET status = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                [(to, now, updated_by, i) for i, to in plan.items()])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没改成")
    done = sum(1 for to in plan.values() if to == status)
    verb = {"confirmed": "已确认", "hidden": "已关掉", "pending": "已退回待确认"}[status]
    head = f"{verb} {done} 页。" if done else ""
    return " ".join(s for s in [head, *notes] if s) or f"{verb} 0 页。"


def set_industry(conn, ids: list[int], industry: bool, *, updated_by: str = "") -> str:
    """把几页参考资料放进「行业通识」或放回「公司知识」（2026-10-26 用户：「要给国标的文档打标签，要和公司内容分开管理，
    这属于行业通识」）。只改「单据」那一格的标签（`model.tag_industry` / `untag_industry`），正文没动，**状态照旧**
    （不退回待确认：内容没人改过）。要「维护知识库」。只认公司共享的参考资料：别的类型、个人页一页不动、点名。"""
    if not ids:
        return "没有选中任何页。"
    from bll.knowledge.model import INDUSTRY_DOC_KIND, REFERENCE, is_industry, tag_industry, untag_industry

    where = INDUSTRY_DOC_KIND if industry else "公司知识"
    try:
        found, notes = _split_rules(conn, ids)
        why = _denied(_edit_cap(), [p.owner for p in found] or [""])
        if why:
            return f"{why}，没有改。"
        plan: list[Page] = []
        for p in found:
            if p.kind != REFERENCE:
                notes.append(f"{_named(p)}不是参考资料，没动。")
            elif p.owner:
                notes.append(f"{_named(p)}是个人页，没动。")
            elif is_industry(p) != industry:
                plan.append(tag_industry(p) if industry else untag_industry(p))
        if plan:
            now = clock.now_str()
            conn.executemany(
                f"UPDATE {TABLE} SET doc_kind = ?, feature = ?, layout = ?, stage = ?, customer = ?, match_terms = ?,"
                " priority = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                [(p.doc_kind, p.feature, p.layout, p.stage, p.customer, join_terms(p.match_terms), int(p.priority),
                  now, updated_by, p.db_id) for p in plan])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没改成")
    head = f"放进{where} {len(plan)} 页。" if industry else f"放回公司知识 {len(plan)} 页。"
    return " ".join(s for s in [head, *notes] if s)


def set_internal(conn, ids: list[int], internal: bool, *, updated_by: str = "") -> str:
    """把几页参考资料设成「内控标准」或不再当内控标准（2026-11-08，收件箱拿内控标准比客户加工要求，`model.tag_internal`）。
    同 `set_industry`：只改「单据」那一格的标签，正文没动，**状态照旧**；要「维护知识库」；只认公司共享的参考资料，
    行业通识的不动（先放回公司知识）。"""
    if not ids:
        return "没有选中任何页。"
    from bll.knowledge.model import (INTERNAL_DOC_KIND, REFERENCE, is_industry, is_internal_standard, tag_internal,
                                     untag_internal)

    try:
        found, notes = _split_rules(conn, ids)
        why = _denied(_edit_cap(), [p.owner for p in found] or [""])
        if why:
            return f"{why}，没有改。"
        plan: list[Page] = []
        for p in found:
            if p.kind != REFERENCE:
                notes.append(f"{_named(p)}不是参考资料，没动。")
            elif p.owner:
                notes.append(f"{_named(p)}是个人页，没动。")
            elif is_industry(p):
                notes.append(f"{_named(p)}在行业通识里，没动。")
            elif is_internal_standard(p) != internal:
                plan.append(tag_internal(p) if internal else untag_internal(p))
        if plan:
            now = clock.now_str()
            conn.executemany(
                f"UPDATE {TABLE} SET doc_kind = ?, feature = ?, layout = ?, stage = ?, customer = ?, match_terms = ?,"
                " priority = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                [(p.doc_kind, p.feature, p.layout, p.stage, p.customer, join_terms(p.match_terms), int(p.priority),
                  now, updated_by, p.db_id) for p in plan])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没改成")
    head = f"设为{INTERNAL_DOC_KIND} {len(plan)} 页。" if internal else f"不再当{INTERNAL_DOC_KIND} {len(plan)} 页。"
    return " ".join(s for s in [head, *notes] if s)


def set_file(conn, ids, file_id, *, only_if_empty: bool = False, gate: bool = True) -> tuple[int, str]:
    """给这几页挂上原件（`knowledge_pages.file_id`，2026-11-08 知识库原件）。**只改 file_id 那一格**：状态、
    `updated_at` / `updated_by` 都不动——挂原件不是改内容，不退回待确认，「最后改的人」也不该变成挂原件的人。
    `only_if_empty`：只挂到还没挂东西的页上。`gate`：改已有的公司页要「维护知识库」（自己的个人页不拦）；
    刚由这一次导入存进库的页、内容已经证实是同一份的（认法 ①②④）由调用方传 `gate=False`。
    旧的规则行一行不动。返回 (挂上了几页, 那一句)。"""
    want = []
    for i in ids or ():
        try:
            want.append(int(i))
        except (TypeError, ValueError):
            continue
    if not want:
        return 0, "没有选中任何页。"
    try:
        found, notes = _split_rules(conn, want)
        if not found:
            return 0, " ".join(notes) or "没有选中任何页。"
        if gate:
            why = denied(_edit_cap(), [p.owner for p in found])
            if why:
                return 0, f"{why}，原件没有挂上。"
        fid = None if file_id in (None, "") else int(file_id)
        changed = 0
        for start in range(0, len(found), _IN_CHUNK):
            chunk = [p.db_id for p in found[start:start + _IN_CHUNK]]
            marks = ",".join("?" * len(chunk))
            sql = f"UPDATE {TABLE} SET file_id = ? WHERE id IN ({marks})"
            if only_if_empty:
                sql += " AND file_id IS NULL"
            cur = conn.execute(sql, (fid, *chunk))
            changed += max(0, int(cur.rowcount or 0))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return 0, _trouble(exc, "原件没有挂上")
    head = f"已给 {changed} 页挂上原件。" if changed else "原件没有挂上。"
    return changed, " ".join(s for s in [head, *notes] if s)


def confirm_now(conn, page_id: int, *, updated_by: str = "") -> tuple[bool, str]:
    """存完当场确认一页（用户记忆、画像：自己的页存了就生效）。**只走 `set_status` 那一条路**，权限与闸门照拦。
    返回 (这一页现在是不是已确认, 那一句)。确认之后再读一遍状态，不靠解析那句话判成没成。"""
    said = set_status(conn, [int(page_id)], "confirmed", updated_by=updated_by)
    try:
        row = conn.execute(f"SELECT status FROM {TABLE} WHERE id = ?", (int(page_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("公司知识：确认之后读状态没成：%s: %s", type(exc).__name__, exc)
        return False, said
    return (row is not None and str(row["status"] or "") == "confirmed"), said


def delete_pages(conn, ids: list[int], *, updated_by: str = "") -> str:
    """删页。公司共享的页要「维护知识库」；自己的个人页不拦。旧的规则行不动（点名）。
    收尾尽力把这几页的分类行一起删掉（2026-11-08，`classify.forget`，不说话）；原件那一行与 OSS 对象都不动——
    没人引用的原件谁都看不见，同样内容再导入按 sha 认回来、不用再传。"""
    if not ids:
        return "没有选中任何页。"
    try:
        found, notes = _split_rules(conn, ids)
        if not found:
            return " ".join(notes) or "没有选中任何页。"
        why = _denied(_edit_cap(), [p.owner for p in found])
        if why:
            return f"{why}，没有删。"
        conn.executemany(f"DELETE FROM {TABLE} WHERE id = ?", [(p.db_id,) for p in found])
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        if is_missing_table(exc):
            return MISSING_SAID
        return _trouble(exc, "没删成")
    try:
        from bll.knowledge import classify

        classify.forget(conn, [f"db:{p.db_id}" for p in found])
    except Exception as exc:  # noqa: BLE001 - 分类行没清掉不该把删页的结果吞掉
        _LOG.warning("公司知识：删页之后清分类行出错：%s: %s", type(exc).__name__, exc)
    return " ".join(s for s in [f"已删除 {len(found)} 页。", *notes] if s)


def import_pages(conn, pages: list[Page], *, owner: str = "", status: str = "pending",
                 updated_by: str = "") -> tuple[int, int, str]:
    """整批放进库里（导入别人给的文件 / 资料切页）。返回 (存进几页, 跳过几页, 一句话)。

    同 owner 下已有同 slug 的页**不覆盖**，跳过并计数——别人给的文件里可能装着一份你已经改过的页。
    权限：往公司共享里整批导要「维护知识库」，没有就一页不导；导成「已确认」还要「审核确认」，没有就整批降成待确认。
    导进自己的个人页不拦。规则、带收件规则记号的页不收（写入口那一道），没存进去的说出第一页的原因。"""
    from bll.auth import caps

    why = _denied(_edit_cap(), [owner])
    if why:
        return 0, len(pages), f"{why}，一页都没有导。"
    note = ""
    if status == "confirmed" and _denied(caps.KB_REVIEW, [owner]):
        status, note = "pending", "没有「审核确认」权限，都作为待确认的提议导入；"
    kept = taken = 0
    refused: list[str] = []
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
            taken += 1
            continue
        ok, said_one, db_failed = _add_page(conn, page, updated_by)
        if db_failed:
            # 0.9.0 放行审：原先把这句扔掉、数成「跳过（已有同名的页，或键不合法）」，没授权时人会去翻文件找重名
            head = f"存进 {kept} 页之后停下了：" if kept else ""
            return kept, len(pages) - kept, head + said_one
        if ok:
            kept += 1
        else:
            refused.append((said_one[len("没存："):] if said_one.startswith("没存：") else said_one).rstrip("。"))
    said = f"{note}存进 {kept} 页"
    if taken:
        said += f"，跳过 {taken} 页（已有同名的页）"
    if refused:
        said += f"；{len(refused)} 页没存进去：{refused[0]}"
    if status == "pending" and kept:
        said += "；都是「待确认」"
    return kept, taken + len(refused), said + "。"
