"""JX 订单的采用：tb_hrmpdteam_order → orders（+ 图纸 URL → files）。

口径（2026-09-05 拍板：单号以 LKD ERP 的 JX 号为准，ERPF 只采用不生成）
---------------------------------------------------------------------
- **只从班组订单表采用订单**（人工录入的真订单，含图纸 URL）：按 `contract_no = 单号` 幂等
  upsert 进 orders，`source='pdteam'`，`external_order_no` 记采用的号，`external_ref` 记来源主键。
- 已有的订单只补空着的客户 / 项目 / 来源字段，**不覆盖**运营在 ERPF 里改过的值。
- `del_flag`：班组订单删除写 '2'，跳过。
- `external_order_exists_remote(conn, no)`：order_ops 建单 / 换单号时的远端校验——JX 形态的号在
  班组订单表**或补片表**里查得到才允许当单号；表读不了时抛 dbapi.Error，调用方按「查不到」
  处理（不放行）。查号仍看两张表，采用只看一张，两件事别混。

**补片表为什么不再当订单拉**（2026-09-07 用户拍板「那 348 单完全是干扰项」）
--------------------------------------------------------------------
`tb_api_erp_bupian` 是**补破片明细**：一行一片破损补片，1200+ 行里 `DISTINCT sodjno` 出来
340 个号，是历史补片记录而不是待办订单。2026-09-06 首次同步把它们全采用进 RDS，接单页一下子
多出 340 个空壳单，把真正在做的几单淹没了。现在改成：补片表只作**查号依据**与流程卡号
（`scdjno` ↔ `task_lines.flow_card`）的对照来源，不再自动建单。真要做那一单时，人工填那个
JX 号建单即可——查得到就放行，这条路没堵。
"""

from __future__ import annotations

import sqlite3

from bll import dates
from bll.erp_link.drawings import register_url_files, split_urls

_PDTEAM_SQL = ("SELECT pdteam_id, order_no, customer, project_name, order_date, drawing_url, del_flag"
               " FROM tb_hrmpdteam_order")
#: 补片表只用来**查号**（见文件头），不再 SELECT DISTINCT 出来建单。
#:
#: 过滤写成**白名单**（只认 '0' / 空 / NULL 为有效），不写成「排除 '1'」：2026-09-07 在真库上
#: 实测这张表 1270 行**全是 '0'**，一条删除记录都没有——也就是说「删除写 '1'」这个约定
#: （结构说明第五节，当初照源码记的）在数据上根本验证不了。白名单写法下，对方将来无论用
#: '1' 还是 '2' 标删除，都不会被我们误当成有效行收进来。同库其它读表一律照这个口径。
_ALIVE = "(del_flag IS NULL OR del_flag = '0' OR del_flag = '')"
_BUPIAN_EXISTS_SQL = (f"SELECT 1 FROM tb_api_erp_bupian WHERE sodjno = ? AND {_ALIVE} LIMIT 1")


def _iso_date(value) -> str:
    """班组订单表的 order_date → ISO。库里给的是 DATETIME / DATE（原样认），或一串文字。

    认法只认 `bll/dates.parse` 一份（2026-10-04 第五波 W21）：原先文字一律截前 10 个字，
    「2026/8/14」这种原样进库、「2026 年 08月 14日」截成「2026 年 08月」。年份只认四位；
    **认不出照旧截前 10 个字**（原先那条退路，「2026-08-14 10:00:00」截出来本来就对）。
    """
    if value is None:
        return ""
    got = dates.parse(value)
    if got is not None:
        return dates.iso(got)
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else text


def adopt_order(conn: sqlite3.Connection, no: str, *, customer: str = "", project_name: str = "",
                order_date: str = "", source: str = "lkd", external_ref: str = "") -> tuple[int, bool]:
    """按单号采用一单：有就补空字段并返回 (id, False)；没有就新建返回 (id, True)。"""
    from bll.store.order_ops import find_order

    no = (no or "").strip()
    customer = (customer or "").strip()
    project_name = (project_name or "").strip()
    row = find_order(conn, no)
    if row is not None:
        oid = int(row["id"])
        sets, params = [], []
        if customer and not str(row.get("customer") or "").strip():
            sets += ["customer = ?", "customer_raw = ?"]
            params += [customer, customer]
        if project_name and not str(row.get("project_name") or "").strip():
            sets.append("project_name = ?")
            params.append(project_name)
        if order_date and not str(row.get("order_date") or "").strip():
            sets.append("order_date = ?")
            params.append(order_date)
        if not str(row.get("external_order_no") or "").strip():
            sets += ["external_order_no = ?", "source = ?", "external_ref = ?"]
            params += [no, source, external_ref]
        if sets:
            conn.execute(f"UPDATE orders SET {', '.join(sets)} WHERE id = ?", [*params, oid])
        return oid, False
    cur = conn.execute(
        "INSERT INTO orders(contract_no, customer, customer_raw, project_name, status, order_date,"
        " external_order_no, source, external_ref) VALUES(?,?,?,?,'draft',?,?,?,?)",
        (no, customer, customer, project_name, order_date, no, source, external_ref))
    if customer:
        try:
            from bll.sources.store import upsert_customer

            upsert_customer(conn, customer)
        except Exception:  # noqa: BLE001 - 建档失败不该拦住采用单号
            pass
    return int(cur.lastrowid), True


def pull_external_orders(conn: sqlite3.Connection) -> str:
    """同步班组订单里的 JX 单号（含图纸 URL）。返回中文汇总。

    **不碰补片表**——理由见文件头：那是补破片明细，不是待办订单（2026-09-07 拍板）。
    """
    pd_total = pd_new = files_new = 0
    for r in conn.execute(_PDTEAM_SQL).fetchall():
        if str(r["del_flag"] or "") == "2":
            continue
        no = str(r["order_no"] or "").strip()
        if not no:
            continue
        pd_total += 1
        customer = str(r["customer"] or "").strip()
        oid, created = adopt_order(conn, no, customer=customer,
                                   project_name=str(r["project_name"] or ""),
                                   order_date=_iso_date(r["order_date"]),
                                   source="pdteam", external_ref=f"pdteam:{r['pdteam_id']}")
        pd_new += int(created)
        files_new += register_url_files(conn, oid, customer, split_urls(r["drawing_url"]))
    conn.commit()
    # 图纸登记完会顺手接进 ERPF 私有桶（drawings.register_url_files）。没接成的**要说出来**：
    # 只有一条指向对方公共读桶的 URL，等于文件本体不在我们手里，对方一改一删就没了（铁律 3）。
    stuck = int(conn.execute(
        "SELECT COUNT(1) FROM files WHERE kind = 'url'"
        " AND (oss_key IS NULL OR oss_key = '')").fetchone()[0])
    tail = f"云端图纸里还有 {stuck} 份没进本程序的私有桶（只有链接）。" if stuck else ""
    return (f"订单：班组订单 {pd_total} 单（新采用 {pd_new}，图纸新登记 {files_new} 份）。"
            f"补片表只作查号用，不再自动建单。{tail}")


def external_order_exists_remote(conn: sqlite3.Connection, no: str) -> bool:
    """JX 号在综合管理系统的两张表里有没有。表读不了会抛 dbapi.Error（调用方当查不到）。"""
    no = (no or "").strip()
    if not no:
        return False
    if conn.execute(
            "SELECT 1 FROM tb_hrmpdteam_order WHERE order_no = ?"
            f" AND {_ALIVE} LIMIT 1", (no,)).fetchone() is not None:
        return True
    # 补片表仍然查（人要做那一单时填得进去），只是不再据它自动建单
    return conn.execute(_BUPIAN_EXISTS_SQL, (no,)).fetchone() is not None
