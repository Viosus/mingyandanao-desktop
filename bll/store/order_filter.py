"""订单筛选与索引模块：订单页筛选栏与 AI 任务单查询共用的**唯一 WHERE 入口**。

口径（贴着数据的现实长，2026-08-29）：订单页表格里列的是**生产任务单**
（task_sheets，380 张来自 77 个客户），「筛选订单」= 在任务单清单上按
客户 / 项目 / 业务员 / 质量等级 / 制单日期过滤。筛选永远走
参数化 SQL，绝不把用户输入拼进 SQL 字符串（规则 > AI，铁律 1）。

库侧索引在 `bll/store/db.py` 的 `_INDEXES`（task_sheets 的 customer / salesman /
order_date / project_name / quality_grade，连 task_no 共六列），每次 connect
幂等建好——那几行 CREATE INDEX 就是本模块作为「索引插件」的落点。

本模块不持有连接、不 import ui（铁律 9）；异常只抛中文人话（铁律 6）。

全局检索（2026-09-05，用户第 1 条）
--------------------------------
接单页的检索栏升级为**三个页签共用**的全局条件：`LedgerFilter` 是解析后的条件对象，
`resolve_filters()` 把检索栏的原始文本解析一次（客户全名精确命中 → 展开成标准名 + 简称 +
别名；订单号文本 → LIKE 命中的 order_id 集；日期格式校验），台账、文件、沟通记录三路
都吃它。「当前单」= 订单号框**精确**等于某一单的 order_no（资源页自己判，本模块只给集合）。

2026-10-23 只用订单号（用户「把现有结构里的合同号和任务单号都弃用，只用订单号」）：检索栏的「任务单号」
那一格删了（`task_no` 条件随之拿掉），订单号框只认 `orders.order_no`（原先还认单据号）。关键词检索任务单时
任务单号那一列照旧在检索面里——那是任务单上印的字，里面带着订单号。
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

#: 制单日期恒为 ISO `YYYY-MM-DD`（CONVENTIONS.md 名册）。筛选用文本比较即
#: 日期比较；格式不对直接拒绝，绝不带着错条件静默返回空表（铁律 3：缺值如实说）。
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: LIKE 模糊匹配的列（关键词筛选的检索面；与 AI 工具 query_task_sheets
#: 原先的口径一致：单号/客户/项目/产品/业务员）。
_KEYWORD_COLUMNS = ("task_no", "customer", "project_name", "product_name", "salesman")

#: 各筛选条件的界面叫法（describe_filters 的人话翻译用；顺序即展示顺序）。
_FILTER_ZH = (
    ("customer", "客户"),
    ("project_name", "项目"),
    ("salesman", "业务员"),
    ("quality_grade", "质量等级"),
    ("date_from", "制单日期从"),
    ("date_to", "制单日期到"),
    ("keyword", "关键词"),
)


def _clean(value) -> str:
    return str(value or "").strip()


def build_task_sheet_where(
    *,
    customer: str = "",
    project_name: str = "",
    salesman: str = "",
    quality_grade: str = "",
    date_from: str = "",
    date_to: str = "",
    keyword: str = "",
    customer_names: list[str] | tuple[str, ...] = (),
    order_id: int | None = None,
    order_ids: list[int] | tuple[int, ...] | None = None,
) -> tuple[str, list]:
    """拼任务单筛选的 WHERE 片段与参数。片段恒以 `WHERE 1=1` 开头，可直接
    接在 `SELECT … FROM task_sheets` 之后。日期格式不对抛中文 ValueError。

    `customer` 是筛选栏手填的**包含**匹配；`customer_names` 是客户全名精确命中后展开的
    **精确**名单（标准名 + 简称 + 别名，2026-09-04），两者可叠加。
    `order_id` 只看某一单；`order_ids` 是订单号框 LIKE 命中的 id 集（2026-09-05），
    **空集 = 一个都不中 → 恒假**（不是「不筛」，不能把没命中偷换成全量）。
    """
    conds: list[str] = []
    params: list = []

    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20，bll/auth/limits.py）：只看挂在已确认的单上的任务单。
    # 资源页按业务员筛文件夹、关键词定位、导出台账、AI 查任务单都走这一份 WHERE
    from bll.auth import limits

    cond = limits.orders_where()
    if cond:
        conds.append(f"order_id IN (SELECT id FROM orders WHERE {cond})")

    names = [n for n in (customer_names or ()) if _clean(n)]
    if names:
        conds.append(f"customer IN ({','.join('?' * len(names))})")
        params += [_clean(n) for n in names]

    if order_id is not None:
        conds.append("order_id = ?")
        params.append(int(order_id))

    if order_ids is not None:
        ids = [int(i) for i in order_ids]
        if ids:
            conds.append(f"order_id IN ({','.join('?' * len(ids))})")
            params += ids
        else:
            conds.append("0 = 1")

    for column, value in (
        ("customer", customer),
        ("project_name", project_name),
        ("salesman", salesman),
    ):
        v = _clean(value)
        if v:
            conds.append(f"{column} LIKE ?")
            params.append(f"%{v}%")

    grade = _clean(quality_grade)
    if grade:
        conds.append("quality_grade = ?")
        params.append(grade)

    for column, value, op in (
        ("order_date", date_from, ">="),
        ("order_date", date_to, "<="),
    ):
        v = _clean(value)
        if not v:
            continue
        if not _DATE_RE.match(v):
            raise ValueError("制单日期格式不对，不是 YYYY-MM-DD。")
        conds.append(f"{column} {op} ?")
        params.append(v)

    kw = _clean(keyword)
    if kw:
        conds.append("(" + " OR ".join(f"{c} LIKE ?" for c in _KEYWORD_COLUMNS) + ")")
        params += [f"%{kw}%"] * len(_KEYWORD_COLUMNS)

    where = "WHERE " + " AND ".join(conds) if conds else "WHERE 1=1"
    return where, params


def filter_task_sheets(
    conn: sqlite3.Connection, *, limit: int = 0, **filters
) -> list[dict]:
    """按条件筛任务单，按任务单号排序。limit <= 0 表示不限。

    返回整行 dict（含 id/file_id/order_id/page_no）。资源页「导出台账」按检索条件取这一份。
    """
    where, params = build_task_sheet_where(**filters)
    sql = f"SELECT * FROM task_sheets {where} ORDER BY task_no"
    if limit and limit > 0:
        sql += " LIMIT ?"
        params.append(int(limit))
    return [dict(r) for r in conn.execute(sql, params)]


def task_sheet_count(conn: sqlite3.Connection, **filters) -> int:
    """按条件数任务单张数——与 `filter_task_sheets` 同一份 WHERE，只数不取行
    （资源页台账那句「共 N 张任务单」靠这个数）。"""
    where, params = build_task_sheet_where(**filters)
    return int(conn.execute(f"SELECT COUNT(*) AS n FROM task_sheets {where}", params).fetchone()["n"])


def locate_task_sheet(conn: sqlite3.Connection, keyword: str, **filters) -> tuple[int, dict | None]:
    """按关键词找任务单：`(命中张数, 第一张)`；第一张按任务单号排（同 `filter_task_sheets`），
    只带 id / task_no / order_id 三格。没命中给 `(0, None)`。

    2026-10-04（卡顿与瘦身 D2）：资源页「按关键词定位」原先把**全部**任务单整行取回来、逐格摆进一张
    建着不挂的表、再在格子里找字——那张表删了，换成这里一条 COUNT + 一条 LIMIT 1，走同一份 WHERE
    （关键词按 `_KEYWORD_COLUMNS` 那五列 LIKE，叠检索栏的条件）。"""
    where, params = build_task_sheet_where(keyword=keyword, **filters)
    n = int(conn.execute(f"SELECT COUNT(*) AS n FROM task_sheets {where}", params).fetchone()["n"])
    if not n:
        return 0, None
    row = conn.execute(f"SELECT id, task_no, order_id FROM task_sheets {where} ORDER BY task_no LIMIT 1",
                       params).fetchone()
    if row is None:              # 两句之间别处删光了：当没命中说，不编一张出来
        return 0, None
    return n, dict(row)


def task_sheet_counts(conn: sqlite3.Connection) -> dict[int, int]:
    """每个订单名下的任务单张数（不看筛选条件）——资源页「订单概况」范围视图那一句
    「订单：N 个（其中 M 个已有任务单）」用。原先还喂订单主表的「任务单数」列（2026-09-07
    「订单为主、任务单为详情」），那一列 2026-09-25 去掉了。没挂单号的任务单不计入任何订单。"""
    out: dict[int, int] = {}
    for r in conn.execute("SELECT order_id, COUNT(*) AS n FROM task_sheets"
                          " WHERE order_id IS NOT NULL GROUP BY order_id"):
        out[int(r["order_id"])] = int(r["n"])
    return out


def describe_filters(**filters) -> str:
    """把生效中的筛选条件翻成中文人话；没有条件返回空串。"""
    bits: list[str] = []
    names = [n for n in (filters.get("customer_names") or ()) if _clean(n)]
    if names and not _clean(filters.get("customer", "")):
        bits.append(f"客户「{_clean(names[0])}」")       # 第一个是用户选中的那个名字
    order_no = _clean(filters.get("order_no", ""))
    if order_no:
        bits.append(f"订单号「{order_no}」")
    for key, zh in _FILTER_ZH:
        v = _clean(filters.get(key, ""))
        if v:
            bits.append(f"{zh}「{v}」")
    return "、".join(bits)


# ---------------------------------------------------------------- 全局检索条件（2026-09-05）

_SHEET_ONLY_KEYS = ("project_name", "salesman", "quality_grade")


@dataclass(frozen=True)
class LedgerFilter:
    """检索栏解析后的条件。三个页签共用；缺省实例 = 不筛。"""

    customer: str = ""                           # 手填客户文本（包含匹配）；精确命中时为空
    customer_names: tuple[str, ...] = ()         # 精确命中：标准名 + 简称 + 别名（第一个是用户填的）
    order_no: str = ""                           # 订单号框原文（描述与「当前单」判定用）
    order_ids: tuple[int, ...] | None = None     # 订单号框 LIKE 命中的 order_id；None = 没填订单号
    project_name: str = ""
    salesman: str = ""
    quality_grade: str = ""
    date_from: str = ""
    date_to: str = ""

    def sheet_kwargs(self) -> dict:
        """给 build_task_sheet_where / filter_task_sheets 的关键字参数（台账口径：日期 = 制单日期）。"""
        return {
            "customer": self.customer, "customer_names": self.customer_names,
            "order_ids": self.order_ids,
            "project_name": self.project_name, "salesman": self.salesman,
            "quality_grade": self.quality_grade, "date_from": self.date_from,
            "date_to": self.date_to,
        }

    def sheet_only_where(self) -> tuple[str, list]:
        """只含任务单专有条件（项目 / 业务员 / 等级）的 WHERE——文件与沟通记录
        经 task_sheets 反查时用；日期不在其中（那两路按各自的时间列筛）。"""
        return build_task_sheet_where(**{k: getattr(self, k) for k in _SHEET_ONLY_KEYS})

    def has_sheet_conds(self) -> bool:
        return any(_clean(getattr(self, k)) for k in _SHEET_ONLY_KEYS)

    def is_empty(self) -> bool:
        return not (self.customer or self.customer_names or self.order_no
                    or self.has_sheet_conds() or self.date_from or self.date_to)

    def describe(self) -> str:
        return describe_filters(customer=self.customer, customer_names=self.customer_names,
                                order_no=self.order_no,
                                project_name=self.project_name, salesman=self.salesman,
                                quality_grade=self.quality_grade, date_from=self.date_from,
                                date_to=self.date_to)


def resolve_filters(conn: sqlite3.Connection, **raw) -> LedgerFilter:
    """把检索栏的原始文本解析成 LedgerFilter。日期格式不对抛中文 ValueError（与台账一致）。

    - 客户文本**精确**等于某客户的标准名 / 简称 / 别名，或等于单据里出现过的客户名
      → 展开成精确名单；否则按包含匹配（LIKE）。
    - 订单号文本 → `order_no LIKE %文本%` 命中的 order_id 集合（可能是空集 = 一个不中），一份合同分几单录进 ERP 的文件夹
      多记的那几个号也认（2026-12-07 第 2 条，`order_ops.add_order_no`）。
      文本先折过（`order_ops.normalize_order_no`：去空白、大写、带分单序的 `JX…​.1` 只留订单号）。
    """
    for key, zh in (("date_from", "制单日期从"), ("date_to", "制单日期到")):
        v = _clean(raw.get(key, ""))
        if v and not _DATE_RE.match(v):
            raise ValueError("制单日期格式不对，不是 YYYY-MM-DD。")

    customer = _clean(raw.get("customer", ""))
    names: tuple[str, ...] = ()
    if customer:
        from bll.store.customer_overview import resolve_customer   # 局部 import：避免循环依赖

        names = tuple(resolve_customer(conn, customer))
        if names:
            customer = ""            # 精确命中就不再做包含匹配

    order_no = _clean(raw.get("order_no", ""))
    order_ids: tuple[int, ...] | None = None
    if order_no:
        from bll.auth import limits   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：别的状态的单不进这一组
        from bll.store.order_ops import EXTRA_NO_PREFIX, normalize_order_no

        wanted = normalize_order_no(order_no)
        # 一个文件夹多记的几个 JX 号（2026-12-07 第 2 条，`order_ops.add_order_no`）按任何一个都找得到
        order_ids = tuple(int(r[0]) for r in conn.execute(
            "SELECT id FROM orders WHERE (order_no LIKE ? OR id IN (SELECT order_id FROM form_drafts"
            " WHERE SUBSTR(form_key, 1, 9) = ? AND form_key LIKE ? AND order_id IS NOT NULL))"
            + limits.order_clause() + " ORDER BY id",
            (f"%{wanted}%", EXTRA_NO_PREFIX, f"{EXTRA_NO_PREFIX}%{wanted}%")))

    return LedgerFilter(
        customer=customer, customer_names=names, order_no=order_no, order_ids=order_ids,
        project_name=_clean(raw.get("project_name", "")),
        salesman=_clean(raw.get("salesman", "")), quality_grade=_clean(raw.get("quality_grade", "")),
        date_from=_clean(raw.get("date_from", "")), date_to=_clean(raw.get("date_to", "")),
    )


# ---------------------------------------------------------------- 检索栏两个下拉的选项（2026-10-26 从资源页挪来，网页版同一份）

def grade_choices(conn: sqlite3.Connection) -> list:
    """等级下拉的选项 = 库里 DISTINCT quality_grade（现场会扩，不写死）。"""
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT quality_grade FROM task_sheets"
        " WHERE TRIM(quality_grade) <> '' ORDER BY quality_grade")]


def salesman_choices(conn: sqlite3.Connection) -> list:
    """业务员下拉的选项 = 库里任务单上出现过的业务员（DISTINCT，去首尾空白）。"""
    names = {str(r[0] or "").strip() for r in conn.execute(
        "SELECT DISTINCT salesman FROM task_sheets WHERE TRIM(salesman) <> ''")}
    return sorted(n for n in names if n)
