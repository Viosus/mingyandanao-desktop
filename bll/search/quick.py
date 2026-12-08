"""快速跳转（Ctrl+K）的查询：打几个字，列出能直接跳过去的东西（2026-09-24 改版）。

得到大脑侧栏顶上有一个「搜索　Ctrl K」框。我们这边它的意思是「**在哪儿、跳过去**」：
- 资源：订单（订单号 / 项目名 / 客户名命中；2026-10-23 起只认订单号）与客户（任务单上出现过的客户名）；
- 文件：文件名命中；
- （原先还有「知识库」记录库条目与「常用功能」两组，2026-10-08 常用功能〔原记录库〕整个删了）
- 页面：按页面名与别名找（「价目表」找到报价、「话术」找到知识库……）。

它接替的是退休的索引栏（`ui/widgets/index_panel.py`）：那一栏的「客户 → 合同 / 任务单」树
与它的搜索框，功能都在这里。

口径：
- **每一组各自容错**：某一组查不出来（没登录连不上库、表缺列），别的组照样出结果；
  查不出来的那一组明说「X 列不出来：原因」，**不当成「没有」**（铁律，`tests/test_db_gate_messages_offscreen.py`
  全页扫的那条口径）。
- **原因只说中文人话**（铁律 6，2026-09-24 复核）：`DbUnavailable` 本来就是中文、原样说；
  别的异常（查询中途断线的 `(2013, "Lost connection …")`、SQLite 的 `database is locked`）
  原文只进 stderr，界面上一律「读库出错了。」。判据只此一处（`reason_of`），
  快速跳转的工作线程连库那一步也走它。
- **比字不分大小写**（2026-09-24 复核）：SQL 的 LIKE 在两个引擎上都不分大小写
  （SQLite 只管 ASCII；RDS 是 `utf8mb4_0900_ai_ci`，全角半角也不分），而 Python 这一侧原先
  逐字比，于是 SQL 找回来的「JX260801合同.xls」被 `jx260801` 这一步筛掉、页面名里的
  「Excel」「AI」用小写就找不到。Python 这边一律过 `_fold`（NFKC + casefold）再比。
- **只读**，不改任何东西；纯 bll、零 Qt。
- 服务器上的客户（明言大脑手机版那边）**这一版不搜**：快速跳转不该为了一个框去等网络。
"""

from __future__ import annotations

import sys
import unicodedata
from dataclasses import dataclass, field

#: 不在文件组里出现的单据类型（导出件、台账、图纸清单、转出来的件都是「产物」不是「资料」）。
#: 名单只认 `customer_overview._NOT_CUSTOMER_DOC_KINDS` 一份（2026-10-04 第五波 W21：原先这里抄了一份，
#: 再多一种产物就得记得改两处）。
from bll.store.customer_overview import _NOT_CUSTOMER_DOC_KINDS as _SKIP_DOC_KINDS

#: 文件组最多往下翻多少行「路径命中」去找「文件名命中」（2026-09-24 复核）。
#: SQL 只能按整条路径 LIKE，目录名命中的那些行（「D:\客户\冠鲁\…」下面每一份）在 Python 这边
#: 按文件名筛掉；原先只取一页（每组条数 × 4）就停，常见的目录名一页就占满了，
#: 真正文件名里带这个词的那几份一条都出不来。现在一页不够就接着翻，翻到这么多行为止
#: ——库里文件是几百份的量级，这个上限只防一个极常见的词把整张表翻一遍。
_FILE_SCAN_MAX = 400

#: 读库出错、但原因不是中文人话时，界面上说的那一句（2026-09-28 铁律 12：不接「稍后再试」）
GENERIC_REASON = "读库出错了。"


def _fold(text) -> str:
    """比字用：全角转半角、大小写折叠（与 RDS 的 `_ai_ci` 排序规则意思对上）。"""
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def reason_of(exc: BaseException, where: str = "quick_search") -> str:
    """查不出来的原因说成一句中文（铁律 6）：库那边给的中文原样说，别的原文只进 stderr。

    只有 `DbUnavailable` 的原文照说——它本来就是写给人看的中文。**别拿「带不带中文」当判据**：
    这台机器的数据盘路径就是中文，`PermissionError` / `FileNotFoundError` 的原文里带着它
    （「[Errno 13] Permission denied: 'D:\\明之言ERPF系统_data\\erpf.db'」），照那个判据会原样摆给人
    （2026-09-24 复核实测）。剩下的——驱动的英文报错、SQLite 的 `database is locked`、带路径的
    系统错误——原文 `repr` 写进 stderr，界面上一律 `GENERIC_REASON`。
    """
    from bll.store.dbapi import DbUnavailable

    text = str(exc or "").strip()
    if isinstance(exc, DbUnavailable) and text:
        return text
    print(f"[{where}] 读库出错: {exc!r}", file=sys.stderr, flush=True)
    return GENERIC_REASON


@dataclass(frozen=True)
class Hit:
    """一条可以跳过去的结果。`page` 为空、`ask` 有字 = 这一条是交给 AI 的一句话。"""

    group: str
    title: str
    subtitle: str = ""
    page: str = ""
    params: dict = field(default_factory=dict)
    ask: str = ""


def _like(text: str) -> str:
    return f"%{text}%"


def _orders(conn, text: str, n: int) -> list[Hit]:
    from bll.auth import limits   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：别的状态的单不列

    from bll.store.order_ops import EXTRA_NO_PREFIX, normalize_order_no

    # 订单号先折过（大写、`JX…​.1` 只留订单号，2026-10-23 只用订单号）；项目、客户照原文找。
    # 一份合同分几单录进 ERP 的文件夹多记的几个号也认（2026-12-07 第 2 条：按任何一个号都搜得到）
    wanted = normalize_order_no(text)
    rows = conn.execute(
        "SELECT id, order_no, customer, project_name, order_date FROM orders"
        " WHERE (order_no LIKE ? OR project_name LIKE ? OR customer LIKE ?"
        " OR id IN (SELECT order_id FROM form_drafts WHERE SUBSTR(form_key, 1, 9) = ? AND form_key LIKE ?"
        " AND order_id IS NOT NULL))"
        + limits.order_clause() + " ORDER BY updated_at DESC, id DESC LIMIT ?",
        (_like(wanted), _like(text), _like(text), EXTRA_NO_PREFIX, EXTRA_NO_PREFIX + _like(wanted),
         int(n))).fetchall()
    out = []
    for r in rows:
        no = str(r["order_no"] or "")
        project = str(r["project_name"] or "")
        customer = str(r["customer"] or "")
        title = project or (f"订单号 {no}" if no else "项目名称未提供")
        bits = [b for b in (customer, f"订单号 {no}" if no and project else "") if b]
        if not no:
            # 没号的单：同一家客户几张都是「项目名称未提供 / 客户」，分不开——带上下单日期（2026-10-23 放行审）
            date = str(r["order_date"] or "").strip()
            bits += [f"{date} 下单" if date else "", "订单号未提供"]
            bits = [b for b in bits if b]
        # 没有订单号的单按编号进它的文件夹（按号锁不上一个空号）
        params = {"order_no": no} if no else {"order_id": int(r["id"])}
        out.append(Hit("资源", title, "　".join(bits), "orders", params))
    return out


def _customers(conn, text: str, n: int) -> list[Hit]:
    from bll.auth import limits

    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只数挂在他看得见的单上的任务单（判据只在 limits 一处）
    seen = limits.order_id_clause("order_id")
    rows = conn.execute(
        "SELECT customer, COUNT(*) AS n FROM task_sheets"
        " WHERE customer LIKE ? AND TRIM(customer) <> ''" + seen
        + " GROUP BY customer ORDER BY customer LIMIT ?", (_like(text), int(n))).fetchall()
    return [Hit("资源", str(r["customer"]), f"客户　任务单 {int(r['n'])} 张", "orders",
                {"customer": str(r["customer"])}) for r in rows]


def _files(conn, text: str, n: int) -> list[Hit]:
    from bll.ai.tools import name_of   # 文件显示名的取法只此一份（2026-10-04 第五波 W21）
    from bll.store.customer_overview import visible_files_cond

    marks = ", ".join("?" for _ in _SKIP_DOC_KINDS)
    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只列挂在已确认的单上的文件（同资源页那一份判据）
    seen, seen_params = visible_files_cond("f")
    sql = ("SELECT f.id, f.src_path, f.archive_path, f.order_id, o.order_no, o.customer"
           " FROM files f LEFT JOIN orders o ON o.id = f.order_id"
           f" WHERE (f.src_path LIKE ? OR f.archive_path LIKE ?)"
           f" AND (f.doc_kind IS NULL OR f.doc_kind NOT IN ({marks}))"
           + (f" AND {seen}" if seen else "")
           + " ORDER BY f.id DESC LIMIT ? OFFSET ?")
    folded = _fold(text)
    batch = max(int(n) * 4, 1)
    out: list[Hit] = []
    offset = 0
    # 一页不够就往下翻（见 `_FILE_SCAN_MAX`）：目录名命中的行不许把文件名命中的挤没
    while len(out) < n and offset < _FILE_SCAN_MAX:
        rows = conn.execute(sql, (_like(text), _like(text), *_SKIP_DOC_KINDS, *seen_params,
                                  batch, offset)).fetchall()
        for r in rows:
            name = name_of(dict(r))
            if not name or folded not in _fold(name):   # 命中的是目录名而不是文件名：不算
                continue
            no = str(r["order_no"] or "")
            oid = r["order_id"]
            # 跳过去之后要**看得见这份文件**（2026-09-24 P6 复核）：资源页改版后 focus=files 的意思是
            # 「进当前单的文件夹」，没挂单的文件原先也带它，于是跳进了人上回点中的那一单、
            # 列的是别家的文件，这一份根本不在里面。没挂单的走「当前范围的全部文件」（scope）；
            # 挂了单但那一单还没有订单号的，按订单编号锁（按号锁不上一个空号）
            if no:
                params = {"order_no": no, "focus": "files"}
                where = f"订单号 {no}"
            elif oid is not None:
                params = {"order_id": int(oid), "focus": "files"}
                where = "所属那一单订单号未提供"
            else:
                params = {"focus": "scope"}
                where = "还没归到哪一单"
            out.append(Hit("文件", name, where, "orders", params))
            if len(out) >= n:
                break
        if len(rows) < batch:
            break
        offset += batch
    return out


#: 组名 → (查询函数, 列不出来时说哪样东西)
_GROUPS = (
    ("资源", _orders, "订单"),
    ("资源", _customers, "客户"),
    ("文件", _files, "文件"),
)


def search_local(conn, text: str, *, per_group: int = 6) -> tuple[list[Hit], list[str]]:
    """按 `text` 在本地库里找。返回 (结果, 列不出来的原因)。

    `text` 为空时什么都不查（原先给「常用功能」，2026-10-08 那个库删了）。
    """
    text = (text or "").strip()
    hits: list[Hit] = []
    problems: list[str] = []
    if not text:
        return hits, problems
    for _group, fn, what in _GROUPS:
        try:
            hits.extend(fn(conn, text, per_group))
        except Exception as exc:  # noqa: BLE001 - 某一组查不出来不拖垮别的组，但要说出来
            # 原因只说中文人话：驱动 / SQLite 的原文进 stderr（铁律 6，`reason_of`）
            problems.append(f"{what}列不出来：{reason_of(exc)}")
    # 岗位用不了那一页的（2026-11-02 按岗位管功能）：要跳过去的那一页根本不摆，这几条也不列
    from bll.auth import features

    return [h for h in hits if not h.page or features.page_allowed(h.page)], problems


def match_pages(text: str, entries) -> list[Hit]:
    """按页面名与别名找页面。`entries` = [(key, 显示名, 别名们, 在哪儿)]，由壳层给。纯函数。

    不分大小写（「excel」找得到 Excel、「ai」找得到明言AI）。
    """
    text = (text or "").strip()
    folded = _fold(text)
    out = []
    for key, title, aliases, where in entries:
        names = [_fold(n) for n in (title, *aliases) if n]
        if text and not any(folded in n or n in folded for n in names):
            continue
        out.append(Hit("页面", title, where, key, {}))
    return out
