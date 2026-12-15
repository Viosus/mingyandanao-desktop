"""对话里「在全库找文件、删文件 / 订单 / 对话、填改订单号、改单据类型」这几件事（2026-10-14）。

由来：用户 2026-10-14 核对明言AI 的六条能力，其中两条——
- 「可否正确读取 RDS 和 OSS，并直接查找和读取其中的文件并进行操作？（删除和修改等操作需要人工确认）」：
  在此之前对话里找文件只有两条路，`order_files`（先得指一单）与 `recent_files`（全库最近登记的最多 50 份），
  没有按文件名、客户、单据类型、日期在全库里搜的工具——「某某客户那份老合同在哪」找不到。
- 拍板「删除要放开到所有，可以推翻 9.04 的那一条，用户确定就行」：2026-09-04 起 AI 一样都不能删
  （`tests/test_ai_no_delete.py` 锁着），这一天推翻。

口径：
1. **删与改都不另写一份逻辑**：删文件走 `bll/store/deletes.delete_files`、删订单走 `deletes.delete_order`、
   删对话走 `chat_service.delete_session_rows`、填 / 改 / 清订单号走 `order_ops.set_order_no`（2026-10-23 只用订单号，
   原先的「换合同号」`rename_order_no` 换成它）、改单据类型走
   `stores.set_doc_kind`——与资源页、对话页按钮走的是同一个函数，口径一个字不差（删文件只删档案与解析内容、
   原件与云端对象不动；删订单只删这一行、名下的东西解绑）。
2. **写操作一律 readonly=False，过确认卡片**；每个写函数配一个 `brief_*`（`ToolSpec.brief`，2026-12-06 起，
   原先叫 `preview_*`、交「动的是：…」几行）：交一句人话说清动的是谁（编号换成名字），人看得懂自己在确认什么
   （铁律 2 的「参数原值回显」）。契约在 `bll/ai/tool_brief.py` 文件头；它抛了由调用方兜住，不拦确认。
   2026-10-15 用户「检查所有页面上的提醒文字，全删」：原先还有一行「删掉之后：…找不回来」，删了，
   确认卡只留问题 + 对象（连带删掉的东西算对象，并进「动的是」）。
3. **删对话不许删眼前这一个**（handler 拿得到 ctx.session_id）：删掉正在说话的这个对话，这一轮的回答就没处存了。
4. 写操作的返回句会印在确认卡上，按铁律 12 只说结果与原因。
5. 找文件只读、只交 file_id / 文件名 / 单据类型 / 挂在哪一单（订单号，没号的写订单 id）/ 客户 / 登记时间，**不交本机路径**
   （同 `order_files` 的口径：交了模型就拿去当路径用）。
6. **知识库原件在这里一份都找不到**（2026-11-08，`customer_overview.KB_ORIGINAL_KIND`）：`search_files` 不列它，交给模型的
   单据类型清单与 `_kind_code` 里也没有「知识库原件」；模型点名找它时回一句知识页用哪两个工具找（`KB_ORIGINAL_ELSEWHERE_SAID`）。
   删文件的确认卡上，原件单列一行「不会动」（`deletes.delete_files` 本来就跳过它）；改单据类型、解析入库碰到看得见的原件，
   弹卡之前就拦下（`precheck_file_set_kind` / `precheck_file_parse`）。
7. **看不见的那几份不碰**（2026-11-08 复核，`split_hidden` / `hidden_refusal`）：改单据类型、解析入库、删除、归到一单
   （`tools._assign_to_order`）先拿编号过 `customer_overview.hidden_file_ids`，看不见的一个字不写，照取件那一句说原因；
   确认卡上不摆它的名字（`tools.file_label` / `file_name` 交空串），删文件的卡写「不在你能看的范围里的编号」，
   不说成「库里已经没有」（看不见不等于没有）。
"""

from __future__ import annotations

import json
import sqlite3

from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, as_list, file_said, int_list, listed, order_arg

#: search_files 一次最多列几份
_SEARCH_CAP = 100

#: 模型点名要找「知识库原件」时回的那一句（只给模型看：知识页与原件在知识库那一边找）
KB_ORIGINAL_ELSEWHERE_SAID = "知识库里的原件不在这里找：找知识页用 kb_page_search，读一页的全文用 kb_page_get。"


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _int(value, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _ints(raw) -> list[int]:
    if isinstance(raw, (int, str)):
        raw = [raw]
    out: list[int] = []
    for x in raw or []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n not in out:
            out.append(n)
    return out


def _strs(raw) -> list[str]:
    if isinstance(raw, str):
        raw = [raw]
    out: list[str] = []
    for x in raw or []:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _business_kinds() -> dict[str, str]:
    """交给模型、给模型认的单据类型：`DOC_KIND_ZH` 去掉「知识库原件」（见文件头第 6 条）。"""
    from bll.store.customer_overview import DOC_KIND_ZH, KB_ORIGINAL_KIND

    return {code: zh for code, zh in DOC_KIND_ZH.items() if code != KB_ORIGINAL_KIND}


def _names_kb_original(text: str) -> bool:
    """模型交的单据类型说的是不是「知识库原件」（码或中文名）。"""
    from bll.store.customer_overview import DOC_KIND_ZH, KB_ORIGINAL_KIND

    text = str(text or "").strip()
    return bool(text) and text in (KB_ORIGINAL_KIND, DOC_KIND_ZH.get(KB_ORIGINAL_KIND, ""))


def _kind_code(text: str) -> str:
    """单据类型：认码也认中文名（「合同」「料单」…）。认不得回空串。「知识库原件」不认（2026-11-08）。"""
    kinds = _business_kinds()
    text = str(text or "").strip()
    if not text:
        return ""
    if text in kinds:
        return text
    for code, zh in kinds.items():
        if zh == text:
            return code
    return ""


# ---------------------------------------------------------------- 在全库找文件（只读）

def search_files(conn: sqlite3.Connection, args: dict) -> str:
    """按文件名 / 客户 / 订单号 / 单据类型 / 登记日期在全库里找文件（只读）。新的在前，能翻页。

    文件名按库里记的原始路径、归档名、云端对象键逐字找（`name_of` 的三个来源）；客户与订单号按这份文件挂着的那一单找
    ——还没挂单的文件按客户 / 订单号找不到（照实在说明里写）。订单号只认 `orders.order_no`（2026-10-23 只用订单号）。
    知识库原件一份都不列（见文件头第 6 条）。"""
    from bll.ai.tools import name_of
    from bll.store.customer_overview import KB_ORIGINAL_KIND, doc_kind_zh

    keyword = str(args.get("keyword") or "").strip()
    customer = str(args.get("customer") or "").strip()
    order_no = str(args.get("order_no") or "").strip()
    kind_text = str(args.get("doc_kind") or "").strip()
    date_from = str(args.get("date_from") or "").strip()
    date_to = str(args.get("date_to") or "").strip()
    limit = _int(args.get("limit"), 20, 1, _SEARCH_CAP)
    offset = _int(args.get("offset"), 0, 0, 1000000)
    if _names_kb_original(kind_text):
        return KB_ORIGINAL_ELSEWHERE_SAID
    kind = _kind_code(kind_text)
    if kind_text and not kind:
        return ("单据类型「" + kind_text + "」认不得，能填的是：" +
                "、".join(f"{c}（{z}）" for c, z in _business_kinds().items()))
    where, params = ["(f.doc_kind IS NULL OR f.doc_kind <> ?)"], [KB_ORIGINAL_KIND]
    if keyword:
        where.append("(f.src_path LIKE ? OR f.archive_path LIKE ? OR f.oss_key LIKE ?)")
        params += [f"%{keyword}%"] * 3
    if customer:
        where.append("(o.customer LIKE ?)")
        params.append(f"%{customer}%")
    if order_no:
        from bll.store.order_ops import normalize_order_no

        where.append("o.order_no LIKE ?")
        params.append(f"%{normalize_order_no(order_no)}%")
    if kind:
        where.append("f.doc_kind = ?")
        params.append(kind)
    if date_from:
        where.append("f.created_at >= ?")
        params.append(date_from)
    if date_to:
        # 只给到日子的时候把那一整天算进去（created_at 是「2026-10-14 09:30:00」这样的串）
        where.append("f.created_at <= ?")
        params.append(date_to + (" 23:59:59" if len(date_to) <= 10 else ""))
    from bll.store.customer_overview import visible_files_cond

    seen, seen_params = visible_files_cond("f")   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：同资源页「所有文件」
    if seen:
        where.append(seen)
        params += seen_params
    sql_where = (" WHERE " + " AND ".join(where)) if where else ""
    base = (" FROM files f LEFT JOIN orders o ON o.id = f.order_id" + sql_where)
    total = conn.execute("SELECT COUNT(*) AS n" + base, tuple(params)).fetchone()
    total_n = int(total["n"] if hasattr(total, "keys") else total[0])
    rows = [dict(r) for r in conn.execute(
        "SELECT f.id, f.src_path, f.archive_path, f.oss_key, f.doc_kind, f.created_at,"
        " o.id AS oid, o.order_no, o.customer" + base + " ORDER BY f.id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset))]
    if not rows:
        if total_n:
            return f"一共 {total_n} 份对得上，第 {offset + 1} 份往后没有了。"
        return "库里没有对得上的文件。"
    out = [{"file_id": int(r["id"]), "文件名": name_of(r) or "（无文件名）",
            "单据类型": doc_kind_zh(r.get("doc_kind")),
            "挂在哪一单": _where_of(r),
            "客户": r.get("customer") or "未提供",
            "登记时间": r.get("created_at") or "未提供"} for r in rows]
    payload: dict = {"一共": total_n, "这次列的是": f"第 {offset + 1}～{offset + len(out)} 份", "文件": out,
                     "说明": "读内容用 read_file，转格式用 convert_file，核对用 check_files，都传 file_id。"}
    if customer or order_no:
        payload["说明"] += "按客户 / 订单号找只找得到已经挂了单的文件。"
    if offset + len(out) < total_n:
        payload["后面还有"] = f"{total_n - offset - len(out)} 份，接着列传 offset={offset + len(out)}"
    return _dump(payload)


# ---------------------------------------------------------------- 删文件

def _file_rows(conn, ids: list[int]) -> tuple[dict[int, dict], set[int]]:
    """确认卡要摆的那几行：(看得见的 {id: 行}, 看不见的那几个编号)。库里没有的两边都不在。"""
    if not ids:
        return {}, set()
    from bll.store.customer_overview import hidden_file_ids

    marks = ",".join("?" * len(ids))
    rows = {int(r["id"]): dict(r) for r in conn.execute(
        "SELECT f.id, f.src_path, f.archive_path, f.oss_key, f.doc_kind, o.id AS oid, o.order_no,"
        " o.customer, o.project_name"
        f" FROM files f LEFT JOIN orders o ON o.id = f.order_id WHERE f.id IN ({marks})", tuple(ids))}
    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：他看不见的那几份不摆名字（删、改单据类型都不碰）。
    # 行带着 doc_kind 交进去（2026-11-08）：一份知识库原件都没有就不为原件多查一次
    hidden = hidden_file_ids(conn, list(rows), rows=list(rows.values()))
    for fid in hidden:
        rows.pop(fid, None)
    return rows, hidden


# ---------------------------------------------------------------- 看不见的那几份（2026-11-08 复核）
#
# 改单据类型、解析入库、删除、归到一单（`tools._assign_to_order`）都先拿编号过一遍 `customer_overview.hidden_file_ids`：
# 看不见的一个字不写，照取件那一句（`tools._library_file`）说原因——「原因，没有删（编号 N）。」。原先这几条只在确认卡上
# 把看不见的那几份当库里没有，handler 照样删、照样改（只看收集完全的账号删得掉别处文件夹里的文件），知识库原件那几句
# （「这一份是知识库里的原件，…」）也照样说给看不到知识库的人听。说法按原因归拢（`hidden_file_said(conn, fid)`
# 对原件与业务文件说的不一样），同一句原因的编号并在一起。

def split_hidden(conn, ids) -> tuple[list[int], list[int]]:
    """(看得见的, 看不见的) 两串编号，都照给的先后、去重；认不出的编号丢掉。判据只在 `customer_overview.hidden_file_ids`。"""
    from bll.store.customer_overview import hidden_file_ids

    clean = _ints(ids)
    hidden = hidden_file_ids(conn, clean) if clean else set()
    return [i for i in clean if i not in hidden], [i for i in clean if i in hidden]


def hidden_refusal(conn, hidden, tail: str) -> str:
    """看不见的那几份那一句：「原因，tail（编号 N、M）。」，原因不一样的各说一句（结果，不指路）。没有就空串。"""
    from bll.store.customer_overview import hidden_file_said

    groups: dict[str, list[int]] = {}
    for fid in _ints(hidden):
        groups.setdefault(hidden_file_said(conn, fid), []).append(fid)
    return "".join(f"{said}，{tail}（编号 {'、'.join(str(i) for i in nums)}）。" for said, nums in groups.items())


def _visible_kb_refusal(conn, args: dict, said: str) -> str:
    """弹确认卡之前（`ToolSpec.precheck`）：`file_id` 是这个人看得见的知识库原件时回 `said`，否则空串（同
    `tools.kb_readonly_refusal` 那一道：别让人确认一张一定做不成的卡）。看不见的、业务文件、编号认不出的交给 handler 说。"""
    from bll.ai.tools import visible_kb_original

    return said if visible_kb_original(conn, args.get("file_id")) else ""


def file_delete(conn: sqlite3.Connection, args: dict) -> str:
    """删几份文件（档案行 + 由它解析出的任务单 / 料单 / 合同 + 数据盘上的老归档副本）。写操作，过确认卡片。
    与资源页「删除」同一个函数（`deletes.delete_files`），原件与云端对象不动。看不见的那几份不删、按原因说（见上）。"""
    from bll.ai.role_gate import deny
    from bll.store.deletes import delete_files

    held = deny("orders.delete", "，没有删。")          # 岗位硬闸（2026-11-02）：界面上不摆的，模型替人点了也不做
    if held:
        return held
    ids = _ints(args.get("file_ids") if args.get("file_ids") is not None else args.get("file_id"))
    if not ids:
        return "参数缺失：file_ids（要删的文件编号）"
    shown, hidden = split_hidden(conn, ids)
    said = delete_files(conn, shown) if shown else ""
    return said + hidden_refusal(conn, hidden, "没有删")


def brief_file_delete(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句：删的是哪几份（连同由它们解析出的任务单、料单、合同）。知识库原件 `delete_files` 不删、
    看不见的与没查到的也不动，各列一行「不会动」——看不见的不摆名字，也不说成没有（看不见不等于没有，2026-10-20）。
    2026-10-15：确认卡只留问题 + 对象，「找不回来」那一类后果不说。"""
    from bll.ai.tools import name_of
    from bll.store.customer_overview import doc_kind_zh, is_kb_original

    ids = int_list(args.get("file_ids") if args.get("file_ids") is not None else args.get("file_id"))
    if not ids:
        return Brief("删除文件（没给是哪几份）。", unit="份")
    rows, hidden = _file_rows(conn, ids)
    kept = [i for i in ids if i in rows and is_kb_original(rows[i])]
    gone = [i for i in ids if i in rows and i not in kept]
    names = [f"《{name_of(rows[i]) or '无文件名'}》（{doc_kind_zh(rows[i].get('doc_kind'))}，编号 {i}，"
             f"{_card_where_of(rows[i])}）" for i in gone]
    lines = list(names) if len(names) > SHOWN_IN_SAID else []
    for head, nums in (("知识库里的原件，不会动", kept),
                       ("不在你能看的范围里，不会动", [i for i in ids if i in hidden]),
                       ("没查到，不会动", [i for i in ids if i not in rows and i not in hidden])):
        if nums:
            lines.append(f"{head}：" + "、".join(f"编号 {i}" for i in nums))
    if gone:
        said = f"删除 {len(gone)} 份文件，连同由它们解析出的任务单、料单、合同：{listed(names, '份')}。"
    else:
        said = f"删除文件：给的 {len(ids)} 个编号里没有会删掉的。"
    return Brief(said, lines=tuple(lines), unit="份")


# ---------------------------------------------------------------- 删订单 / 填改订单号

def _where_of(row: dict) -> str:
    """一份文件挂在哪一单（交给模型的）：订单号；没号的单写订单 id，下一步只能按它点名。"""
    if row.get("oid") is None:
        return "还没挂单"
    no = str(row.get("order_no") or "").strip()
    return f"订单号 {no}" if no else f"订单号未提供（订单 id {int(row['oid'])}）"


def _card_where_of(row: dict) -> str:
    """确认卡上一份文件挂在哪一单：给人看的叫法（`order_ops.order_said`），不摆内部编号。"""
    if row.get("oid") is None:
        return "还没挂单"
    from bll.store.order_ops import order_said

    return "挂在" + order_said(row)


def _card_order(order: dict) -> str:
    """确认卡上一单的叫法：有号「订单号「JX…」（客户 X，项目 Y）」；没号的 `order_said` 本来就是「「客户 · 项目」这一单（订单号未提供）」。"""
    from bll.store.order_ops import order_said

    said = order_said(order)
    if not str(order.get("order_no") or "").strip():
        return said
    return f"{said}（客户 {order.get('customer') or '未提供'}，项目 {order.get('project_name') or '未提供'}）"


def _order_asks(args: dict) -> list[dict]:
    """order_nos / order_ids 点的那几单，一单一份参数（`find_order_arg` 认的样子），照给的先后。"""
    nos = _strs(as_list(args.get("order_nos") if args.get("order_nos") is not None else args.get("order_no")))
    ids = int_list(args.get("order_ids") if args.get("order_ids") is not None else args.get("order_id"))
    return [{"order_no": n} for n in nos] + [{"order_id": i} for i in ids]


def _orders_of(conn, args: dict) -> tuple[list[dict], list[str]]:
    """order_nos（订单号）与 order_ids（还没有订单号的单）指的那几单：(找到的, 找不到的那几句)。
    这个账号看不见的那一单当找不到（`tools.find_order_arg`）。"""
    from bll.ai.tools import find_order_arg

    found: list[dict] = []
    missing: list[str] = []
    seen: set[int] = set()
    for ask in _order_asks(args):
        row, why = find_order_arg(conn, ask)
        if row is None:
            missing.append(why)
            continue
        if int(row["id"]) not in seen:
            seen.add(int(row["id"]))
            found.append(dict(row))
    return found, missing


def order_delete(conn: sqlite3.Connection, args: dict) -> str:
    """删几单（订单）。写操作，过确认卡片。与资源页删订单同一个函数（`deletes.delete_order`）：
    只删这一行，名下的文件、任务单、料单、合同、核对记录、报价、沟通记录一律解绑、内容都还在。"""
    from bll.ai.role_gate import deny
    from bll.store.deletes import delete_order

    held = deny("orders.delete", "，没有删。")          # 岗位硬闸（2026-11-02）
    if held:
        return held
    found, missing = _orders_of(conn, args)
    if not found and not missing:
        return "参数缺失：order_nos（要删的订单号；还没有订单号的单传 order_ids）"
    said = [delete_order(conn, int(o["id"])) for o in found]
    said += [m.rstrip("。") + "。" for m in missing]
    return " ".join(said)


def brief_order_delete(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句：删的是哪几单（客户与项目一起摆）。没查到、这个账号看不见的那几单只写给的号、列一行「不会动」。
    2026-10-15：「删掉之后：这一行找不回来；名下的…只是解绑」那一行后果说明不说。"""
    asks = _order_asks(args)
    if not asks:
        return Brief("删除订单（没给是哪几单）。", unit="单")
    found: list[dict] = []
    missing: list[str] = []
    seen: set[int] = set()
    for ask in asks:
        order, _said = order_arg(conn, ask)
        if order is None:
            missing.append(f"订单号「{ask['order_no']}」" if "order_no" in ask else f"编号 {ask['order_id']}")
        elif int(order["id"]) not in seen:
            seen.add(int(order["id"]))
            found.append(order)
    names = [_card_order(o) for o in found]
    lines = list(names) if len(names) > SHOWN_IN_SAID else []
    if missing:
        lines.append("没查到，不会动：" + "、".join(missing))
    if found:
        said = f"删除 {len(found)} 单：{listed(names, '单')}。"
    else:
        said = f"删除订单：给的 {len(asks)} 单都没查到。"
    return Brief(said, lines=tuple(lines), unit="单")


def _new_nos(args: dict):
    """`new_nos`（这一单该记的全部订单号，2026-12-12）：给了（哪怕空表）回一串，没给回 None。一个字串当一个号。"""
    if "new_nos" not in args or args.get("new_nos") is None:
        return None
    raw = args.get("new_nos")
    if isinstance(raw, str):
        return [raw]
    return [str(x or "") for x in raw] if isinstance(raw, (list, tuple)) else [str(raw)]


def order_rename(conn: sqlite3.Connection, args: dict) -> str:
    """填 / 改 / 清一单的订单号（2026-10-23 只用订单号：ERP 里开了单、号到了就填上；`new_no` 空串 = 清掉）。
    写操作，过确认卡片。与资源页同一个函数（`order_ops.set_order_no`，号的形态与一号一单都在那里判）。
    还没有订单号的单由 `order_id` 指。
    2026-12-12 起一个文件夹能记几个订单号：`new_nos` 交这一单该记的全部号（第一个当订单号；空表 = 都清掉），
    与资源页「订单号」那一窗同一个函数（`order_ops.set_order_numbers`）；`new_no` 照旧只填 / 改 / 清订单号。"""
    from bll.ai.role_gate import deny
    from bll.ai.tools import find_order_arg
    from bll.store.order_ops import set_order_no, set_order_numbers

    held = deny("orders.edit", "，没有改。")          # 岗位硬闸（2026-11-02）
    if held:
        return held

    nos = _new_nos(args)
    if "new_no" not in args and nos is None:
        return ("参数缺失：new_no（填成哪个订单号；要清掉请显式传空串）或 new_nos（这一单该记的全部订单号，"
                "第一个当订单号）")
    row, why = find_order_arg(conn, args, tail="。")
    if row is None:
        return why
    try:
        if nos is not None:
            return set_order_numbers(conn, int(row["id"]), nos)
        return set_order_no(conn, int(row["id"]), str(args.get("new_no") or ""))
    except ValueError as exc:
        return f"订单号没有改：{exc}"


def precheck_order_rename(conn: sqlite3.Connection, args: dict) -> str:
    """弹确认卡之前看一眼（`ToolSpec.precheck`）：新号的形态不对（`LS1` 这类）就当场拦下，别让人确认一张一定执行不成的卡
    （2026-10-23 放行审）。判据就是 `order_ops.order_no_problem`；一号一单照旧由 handler 里的 `set_order_no` 判。
    给的是 `new_nos`（几个号）时核每一个的形态与有没有写两遍（`order_ops.numbers_problem`）。"""
    from bll.ai.role_gate import deny
    from bll.store.order_ops import numbers_problem, order_no_problem

    held = deny("orders.edit", "，没有改。")          # 岗位硬闸（2026-11-02）：卡片都不弹
    if held:
        return held
    nos = _new_nos(args)
    if nos is not None:
        problem = numbers_problem(nos)
        return f"订单号没有改：{problem}" if problem else ""
    raw = str(args.get("new_no") or "").strip()
    if not raw:
        return ""                    # 清掉订单号：没有形态可核
    problem = order_no_problem(raw)
    return f"订单号没有改：{problem}" if problem else ""


def _nos_text(nos: list[str]) -> str:
    """一组号在确认卡上的写法：「「A」，另记「B、C」」；一个都没有写「都清掉」。"""
    if not nos:
        return "都清掉"
    head = f"「{nos[0]}」"
    return head + (f"，另记「{'、'.join(nos[1:])}」" if len(nos) > 1 else "")


def brief_order_rename(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句与这一次动作的名字：这一单原来没号 = 填订单号；有号 = 改订单号；新号是空串 = 清掉订单号。
    给的是 `new_nos`（几个号，2026-12-12）：那一组按先后写（第一个是订单号，后面是另记的）。"""
    from bll.store.order_ops import normalize_order_no, order_no_text, order_numbers

    order, who = order_arg(conn, args)
    who = who or "一单（没给是哪一单）"
    old = str(order.get("order_no") or "").strip() if order is not None else ""
    if order is not None:
        if old:
            who = _card_order(order)
        else:
            # 没号的一单：只用客户与项目认（这一句正要填它的号，不再接「订单号未提供」）
            names = " · ".join(x for x in (str(order.get("customer") or "").strip(),
                                           str(order.get("project_name") or "").strip()) if x)
            who = f"「{names}」这一单" if names else "这一单"
    nos = _new_nos(args)
    if nos is not None:
        wanted = list(dict.fromkeys(normalize_order_no(n.strip()) for n in nos if n.strip()))
        have = order_numbers(conn, int(order["id"])) if order is not None else []
        rows = (Row("哪一单", who), Row("现在的订单号", "、".join(have) if have else ""),
                Row("改成", _nos_text(wanted)))
        if not wanted:
            return Brief(f"清掉{who}的订单号。", rows=rows, title="清掉订单号")
        if have:
            return Brief(f"把{who}的订单号改成{_nos_text(wanted)}。", rows=rows, title="改订单号")
        return Brief(f"把{who}的订单号填成{_nos_text(wanted)}。", rows=rows, title="填订单号")
    if "new_no" not in args:
        return Brief(f"改{who}的订单号（没给改成什么）。", title="改订单号")
    raw = str(args.get("new_no") or "").strip()
    new = normalize_order_no(raw) if raw else ""
    have = order_numbers(conn, int(order["id"])) if order is not None else []
    if len(have) > 1:
        # 这个文件夹另记着号（2026-12-12）：`set_order_no` 只换第一个，清掉时另记的第一个改作订单号——卡上照它之后的样子写（复核）
        after = [new, *[n for n in have[1:] if n != new]] if new else have[1:]
        rows = (Row("哪一单", who), Row("现在的订单号", "、".join(have)), Row("改成", _nos_text(after)))
        if not new:
            return Brief(f"清掉{who}的订单号，原先另记的「{after[0]}」改作订单号。", rows=rows, title="改订单号")
        return Brief(f"把{who}的订单号改成「{new}」。", rows=rows, title="改订单号")
    rows = (Row("哪一单", who), Row("现在的订单号", order_no_text(order) if order is not None else ""),
            Row("改成", f"「{new}」" if new else "清掉"))
    if not new:
        return Brief(f"清掉{who}的订单号。", rows=rows, title="清掉订单号")
    if old or order is None:
        return Brief(f"把{who}的订单号改成「{new}」。", rows=rows, title="改订单号")
    return Brief(f"把{who}的订单号填成「{new}」。", rows=rows, title="填订单号")


# ---------------------------------------------------------------- 改单据类型

def file_set_kind(conn: sqlite3.Connection, args: dict) -> str:
    """改一份文件的单据类型（资源页「改单据类型」同一个函数 `stores.set_doc_kind`，能选的同界面那几种）。写操作。"""
    from bll.ai.role_gate import deny
    from bll.store.customer_overview import EDITABLE_DOC_KINDS, doc_kind_zh
    from bll.store.stores import set_doc_kind

    held = deny("orders.edit", "，没有改。")          # 岗位硬闸（2026-11-02）
    if held:
        return held
    ids = _ints(args.get("file_id"))
    if not ids:
        return "参数缺失：file_id"
    kind = _kind_code(str(args.get("doc_kind") or ""))
    if kind not in EDITABLE_DOC_KINDS:
        return ("单据类型只能改成：" + "、".join(f"{c}（{doc_kind_zh(c)}）" for c in EDITABLE_DOC_KINDS) + "。")
    _shown, hidden = split_hidden(conn, ids[:1])        # 看不见的不改、按原因说（2026-11-08 复核）
    if hidden:
        return hidden_refusal(conn, hidden, "单据类型没有改")
    return set_doc_kind(conn, ids[0], kind)


def precheck_file_set_kind(conn: sqlite3.Connection, args: dict) -> str:
    """弹卡之前：看得见的知识库原件当场回 `stores.KB_KIND_LOCKED_SAID`（`set_doc_kind` 一定拒它，2026-11-08 复核）；
    看得见的、现在就是要改成的那一种，当场回「已经是」——2026-12-15 助手真跑：解析入库已经把类型定成料单，模型又要
    「改成料单」，卡上摆着「从料单改成料单」等人点。"""
    from bll.ai.tools import _shown_row
    from bll.store.customer_overview import doc_kind_zh
    from bll.store.stores import KB_KIND_LOCKED_SAID

    said = _visible_kb_refusal(conn, args, KB_KIND_LOCKED_SAID)
    if said:
        return said
    ids = int_list(args.get("file_id"))
    kind = _kind_code(str(args.get("doc_kind") or ""))
    row = _shown_row(conn, ids[0]) if ids and kind else None
    if row is not None and str(row.get("doc_kind") or "") == kind:
        return f"单据类型已经是「{doc_kind_zh(kind)}」，没有改。"
    return ""


def brief_file_set_kind(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句：哪份文件的单据类型从什么改成什么。看不见的那一份不摆名字与现在的类型（`tools._shown_row`）。"""
    from bll.ai.tools import _shown_row, name_of
    from bll.store.customer_overview import doc_kind_zh

    ids = int_list(args.get("file_id"))
    kind = _kind_code(str(args.get("doc_kind") or ""))
    new = doc_kind_zh(kind) if kind else (str(args.get("doc_kind") or "").strip() or "（没给）")
    if not ids:
        return Brief(f"把一份文件（没给是哪一份）的单据类型改成「{new}」。")
    row = _shown_row(conn, ids[0])
    if row is None:
        what = file_said(conn, ids[0])
        return Brief(f"把{what}的单据类型改成「{new}」。", rows=(Row("哪份文件", what), Row("改成", new)))
    what = f"《{name_of(row) or '无文件名'}》（编号 {ids[0]}）"
    old = doc_kind_zh(row.get("doc_kind"))
    return Brief(f"把{what}的单据类型从「{old}」改成「{new}」。",
                 rows=(Row("哪份文件", what), Row("现在的类型", old), Row("改成", new)))


# ---------------------------------------------------------------- 解析入库（库里已有的文件）

def file_parse(conn: sqlite3.Connection, args: dict) -> str:
    """把库里已登记的一份文件解析入库（读成料单 / 合同 / 任务单明细写进业务库），写回原来那条档案、不新登记
    （2026-10-14 用户「解析入库还是需要的」；`bll/sources/reparse.parse_registered`）。写操作，过确认卡片。
    `order_no` / `order_id` = 挂到哪一单（合同也挂到这一单，2026-10-23 起合同上的合同号不读）；不给就照这份文件原来挂的。"""
    from bll.ai.role_gate import deny
    from bll.ai.tools import find_order_arg
    from bll.sources.reparse import parse_registered

    held = deny("orders.import", "，没有解析。")        # 岗位硬闸（2026-11-02）：解析入库归「导入资料」
    if held:
        return held
    ids = _ints(args.get("file_id"))
    if not ids:
        return "参数缺失：file_id"
    _shown, hidden = split_hidden(conn, ids[:1])        # 看不见的不取件、不解析，按原因说（2026-11-08 复核）
    if hidden:
        return hidden_refusal(conn, hidden, "没有解析")
    order_id = None
    if str(args.get("order_no") or "").strip() or args.get("order_id") not in (None, ""):
        row, why = find_order_arg(conn, args, tail="，没有解析。")
        if row is None:
            return why
        order_id = int(row["id"])
    return parse_registered(conn, ids[0], order_id=order_id).said


def brief_file_parse(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句：把哪份文件解析入库、挂到哪一单（没指就照这份文件原来挂的）。"""
    ids = int_list(args.get("file_id"))
    what = file_said(conn, ids[0]) if ids else "一份文件（没给是哪一份）"
    _order, who = order_arg(conn, args)
    where = f"挂到{who}" if who else "照这份文件原来挂的那一单"
    return Brief(f"把{what}解析入库，读成明细写进业务库，{where}。",
                 rows=(Row("哪份文件", what), Row("挂到哪一单", who)))


def precheck_file_parse(conn: sqlite3.Connection, args: dict) -> str:
    """弹卡之前：看得见的知识库原件当场回 `reparse.KB_NOT_PARSED_SAID`（`parse_registered` 一定拒它，2026-11-08 复核）。"""
    from bll.sources.reparse import KB_NOT_PARSED_SAID

    return _visible_kb_refusal(conn, args, KB_NOT_PARSED_SAID)


# ---------------------------------------------------------------- 删对话

def chat_session_delete(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    """删几个明言AI 对话（连同里面的全部记录）。写操作，过确认卡片。与对话页右键「删除」同一份 SQL
    （`chat_service.delete_session_rows`）。**不删眼前这一个**：这一轮的回答还要存进去。"""
    from bll.ai.chat_service import delete_session_rows

    ids = _ints(args.get("session_ids") if args.get("session_ids") is not None else args.get("session_id"))
    if not ids:
        return "参数缺失：session_ids（对话编号）"
    current = int(getattr(ctx, "session_id", 0) or 0)
    said = []
    if current in ids:
        ids = [i for i in ids if i != current]
        said.append("眼前这个对话没有删（这一轮的回答还要存进去）。")
    said = [delete_session_rows(conn, i) for i in ids] + said
    return " ".join(s for s in said if s)


def brief_chat_session_delete(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句：删的是哪几个对话（名字、编号、里面几条记录）。眼前这个对话 handler 不删，列一行「不会删」；
    别人的对话不摆名字（`chat_owner.allows`，2026-12-08 起电脑版、网页版同一份；单机模式恒真），和库里没有的一样写没查到。"""
    from bll.ai import chat_owner

    ids = int_list(args.get("session_ids") if args.get("session_ids") is not None else args.get("session_id"))
    if not ids:
        return Brief("删除对话（没给是哪几个）。", unit="个")
    current = int(getattr(ctx, "session_id", 0) or 0)
    rest = [i for i in ids if i != current]
    mine = chat_owner.filter_ids(conn, rest)
    titles: dict[int, str] = {}
    counts: dict[int, int] = {}
    if mine:
        marks = ",".join("?" * len(mine))
        titles = {int(r["id"]): str(r["title"] or "") for r in conn.execute(
            f"SELECT id, title FROM chat_sessions WHERE id IN ({marks})", tuple(mine))}
        counts = {int(r["session_id"]): int(r["n"]) for r in conn.execute(
            f"SELECT session_id, COUNT(*) AS n FROM chat_turns WHERE session_id IN ({marks}) GROUP BY session_id",
            tuple(mine))}
    names = [f"「{titles[i] or '新对话'}」（编号 {i}，{counts.get(i, 0)} 条记录）" for i in mine if i in titles]
    lines = list(names) if len(names) > SHOWN_IN_SAID else []
    if current and current in ids:
        lines.append("眼前这个对话不会删")
    missing = [i for i in rest if i not in titles]
    if missing:
        lines.append("没查到，不会动：" + "、".join(f"编号 {i}" for i in missing))
    if names:
        said = f"删除 {len(names)} 个对话：{listed(names, '个')}。"
    else:
        said = f"删除对话：给的 {len(ids)} 个编号里没有会删掉的。"
    return Brief(said, lines=tuple(lines), unit="个")


def sessions_list(conn: sqlite3.Connection, args: dict) -> str:
    """列明言AI 的对话（编号、名字、最后更新时间、几条记录），删对话之前拿编号用。只读。"""
    keyword = str(args.get("keyword") or "").strip()
    limit = _int(args.get("limit"), 30, 1, 200)
    from bll.ai import chat_owner

    sql = "SELECT id, title, mode, updated_at FROM chat_sessions"
    params: list = []
    where: list[str] = []
    if keyword:
        where.append("title LIKE ?")
        params.append(f"%{keyword}%")
    mine = chat_owner.visible_ids(conn)                 # 只列这个人的（2026-12-08 起两端同一份；单机模式是 None，列全部）
    if mine is not None:
        if not mine:
            return "没有对得上的对话。"
        where.append(f"id IN ({','.join('?' * len(mine))})")
        params.extend(sorted(mine))
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    params.append(limit)
    rows = [dict(r) for r in conn.execute(sql, tuple(params))]
    if not rows:
        return "没有对得上的对话。"
    ids = [int(r["id"]) for r in rows]
    marks = ",".join("?" * len(ids))
    counts = {int(r["session_id"]): int(r["n"]) for r in conn.execute(
        f"SELECT session_id, COUNT(*) AS n FROM chat_turns WHERE session_id IN ({marks}) GROUP BY session_id",
        tuple(ids))}
    return _dump({"对话": [{"session_id": int(r["id"]), "名字": r.get("title") or "新对话",
                          "维护模式": str(r.get("mode") or "") == "maintenance",
                          "最后更新": r.get("updated_at") or "未提供",
                          "几条记录": counts.get(int(r["id"]), 0)} for r in rows]})
