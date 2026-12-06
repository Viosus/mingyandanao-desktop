"""归一词典（`normalize_dict`）的写入口，只此一处（2026-09-29）。

由来：用户 2026-09-29「话术库和归一词典其实就是 ai 规则」，维护要有权限、权限能分发。在此之前归一词典
**没有 bll 写层**——词典页的「添加」「删除选中」各写一条 SQL，新增一律直接生效。收到这里之后：

- **新增**（`add`）：有「维护 AI 规则」直接生效（`confirmed`）；没有就存成待确认（`pending`，= 提议）——
  `bll/check/semantics.Vocabulary.from_db` 本来就只读非待确认的，提议不会影响核对；
- **删**（`delete`）：要「维护 AI 规则」；
- **确认**（`confirm`）：待确认 → 生效，要「审核确认」。
判据在 `bll/auth/caps.py`。

2026-12-05 起它是**行业术语库的公司那一层**（`bll/terms/library.py`：随程序发的一份 + 这张表，同一个词以这张表为准）：
- 一条词可以写「哪家的写法」（只在认得出原件是那家的时候才用）与「厚度后面才认」，两样都写在原词那一格里
  （`terms.encode_variant`：`〈厚〉CH〔信义〕`）——**零 DDL**，1.28.0 及以前的程序把它当一个哪儿都对不上的词，等于不用；
- 类型选「上下位」存成 `is_a`（原词是标准写法的一种，核对时算一边笼统一边具体）；
- 每次写完把这一层刷进本机快照（转格式、审单读文件只读快照，不连库）。
"""

from __future__ import annotations

from bll.auth import caps

CONFIRMED = "confirmed"
PENDING = "pending"
STATUS_ZH = {CONFIRMED: "生效", PENDING: "待确认"}


def _refresh_terms(conn) -> None:
    """这张表改过之后把它刷进术语库的本机快照（刷不成不拦这一次的写）。"""
    try:
        from bll.terms import library as terms

        terms.refresh(conn)
    except Exception:  # noqa: BLE001 - 快照是工作副本，下次刷新再补
        pass


def add(conn, dict_type: str, variant: str, standard: str, *, scope: str = "",
        after_thickness: bool = False) -> tuple[bool, str]:
    """新增一条映射。返回 (存了没有, 一句话)。

    `scope`「哪家的写法」、`after_thickness`「紧跟在厚度后面才认」写进原词那一格（见文件头）；
    类型是「上下位」的存成 `is_a`。"""
    from bll.terms.library import IS_A_KIND, IS_A_TYPE, decode_variant, encode_variant

    dict_type = str(dict_type or "").strip()
    variant, standard = str(variant or "").strip(), str(standard or "").strip()
    if not dict_type or not variant or not standard:
        return False, "类型、原词与标准词都要填。"
    kind = IS_A_TYPE if dict_type in (IS_A_KIND, IS_A_TYPE) else dict_type
    # 原词那一格里自己写着记号的（明言AI 照列表抄回来的）先拆开，再照这一次给的两样重写
    term, own_scope, own_after = decode_variant(variant)
    stored = encode_variant(term, str(scope or "").strip() or own_scope, bool(after_thickness) or own_after)
    if not term:
        return False, "类型、原词与标准词都要填。"
    status = CONFIRMED if caps.has(caps.RULES_EDIT) else PENDING
    conn.execute(
        "INSERT INTO normalize_dict(dict_type, variant, standard, status) VALUES(?,?,?,?)",
        (kind, stored, standard, status))
    conn.commit()
    _refresh_terms(conn)
    if status == PENDING:
        return True, f"已记下「{term}」（待确认：没有「维护 AI 规则」权限）。"
    if kind == IS_A_TYPE:
        return True, f"已添加：「{term}」是「{standard}」的一种。"
    return True, f"已添加：「{term}」统一写成「{standard}」。"


def delete(conn, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何词条。"
    ok, why = caps.check(caps.RULES_EDIT)
    if not ok:
        return f"{why}，没有删。"
    conn.executemany("DELETE FROM normalize_dict WHERE id=?", [(int(i),) for i in ids])
    conn.commit()
    _refresh_terms(conn)
    return f"已删除 {len(ids)} 条。"


def confirm(conn, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何词条。"
    ok, why = caps.check(caps.KB_REVIEW)
    if not ok:
        return f"{why}，没有确认。"
    conn.executemany("UPDATE normalize_dict SET status='confirmed' WHERE id=? AND status='pending'",
                     [(int(i),) for i in ids])
    conn.commit()
    _refresh_terms(conn)
    return f"已确认 {len(ids)} 条。"


def list_entries(conn) -> list[dict]:
    """归一词典全表（按类型、编号排）：知识库那一页与网页版同一条查询（2026-10-26 从知识库页挪来）。"""
    rows = conn.execute(
        "SELECT id, dict_type, variant, standard, status FROM normalize_dict ORDER BY dict_type, id").fetchall()
    return [dict(r) for r in rows]
