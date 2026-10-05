"""CRM 跟进记录：tb_hrmcrm_follow_up → chat_messages（只读镜像，source='crm_follow_up'）。

口径
----
- v1 只接 `owner_type = 'customer'` 的跟进：owner_id 经 customers.crm_customer_id 对到客户名。
  挂在 CRM 销售订单上的（owner_type='order'）要读 tb_hrmcrm_sales_order 才能对上客户，
  那张表 v1 没授权——只数出来如实报，第 2 期再接。
- 幂等键 `source_ref = 'crm:follow:<follow_id>'`：先查再插（MySQL 上这列不是唯一索引）。
- 镜像来的记录在 ERPF 里**不许删**：ERPF 里本来就没有删沟通记录的路（`deletes.delete_chat_messages`
  2026-10-04 随沟通记录页签的右键删除一起删了；删合同号只解绑）。
  它们的真源在综合管理系统，删了下次同步又回来，只会让人误以为删掉了。

成批读、成批写（2026-10-04 卡顿与瘦身第五波合并）
------------------------------------------------
原先每一条跟进先 `SELECT 1 … WHERE source_ref = ?` 查一次、没有再 INSERT 一次：300 条跟进首次同步
562 条语句、再同步 283 条，共库上一条 40～60 毫秒，光这一步就是十几秒到半分钟。现在已经镜像过的
`source_ref` 一次读回来（只读 `crm:follow:` 打头的那些），要插的行收齐了一次 `executemany`（PyMySQL 把
INSERT 并成一条）：首次 5 条、再同步 4 条，写进去的行与原先逐行相同（隔离库比过，见合并那一笔的报告）。
**比的是去掉尾部空白之后的原值，不折大小写**：共库 collation 的 `=` 不看尾部空格（PAD SPACE），这一格
照它；它也不分大小写，而这里不跟——程序自己写的 `crm:follow:<数字>` 只有固定的小写前缀和数字，碰不到
大小写；折了大小写，SQLite 上（`=` 分大小写）就会比原先多认出一条「已经有了」。这不是通用的等价，
只对这一步自己写的键成立。
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime

from bll.erp_link.drawings import split_urls

#: 2026-09-06 真库实测：**这张表没有 del_flag 列**（RDS 与 ECS 两台都没有，
#: 结构说明第五节原先记的 `'0'` 是文档错误，已一并改正）。原先 SQL 带着 del_flag 过滤，
#: 在真库上直接 1054 Unknown column，整步同步失败；测试没抓到是因为替身表自己多建了这一列。
#: 替身表已照真表改回去——**替身要照着真表建，否则等于没测**。
_SQL = ("SELECT follow_id, owner_type, owner_id, follow_type, follow_time, content,"
        " attachment_urls, create_by FROM tb_hrmcrm_follow_up"
        " WHERE owner_type = 'customer'")
_ORDER_TYPE_SQL = "SELECT COUNT(*) FROM tb_hrmcrm_follow_up WHERE owner_type = 'order'"


def _stamp(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d") + " 00:00:00"
    text = str(value).strip()
    return text[:19] if len(text) >= 19 else text


def pull_follow_ups(conn: sqlite3.Connection) -> str:
    """同步 CRM 跟进记录。返回中文汇总。"""
    crm_to_name: dict[int, tuple[int, str]] = {}
    for r in conn.execute("SELECT id, name, crm_customer_id FROM customers"
                          " WHERE crm_customer_id IS NOT NULL").fetchall():
        crm_to_name[int(r["crm_customer_id"])] = (int(r["id"]), str(r["name"] or ""))

    # 已经镜像过的一次读回来（见文件头「成批读、成批写」：去掉尾部空白比原值，不折大小写）
    seen = {str(r["source_ref"] or "").rstrip() for r in conn.execute(
        "SELECT source_ref FROM chat_messages WHERE source_ref LIKE ?", ("crm:follow:%",)).fetchall()}
    total = unknown = 0
    rows: list[tuple] = []
    for r in conn.execute(_SQL).fetchall():
        total += 1
        try:
            owner = int(r["owner_id"])
        except (TypeError, ValueError):
            unknown += 1
            continue
        hit = crm_to_name.get(owner)
        if hit is None:
            unknown += 1
            continue
        customer_id, customer = hit
        ref = f"crm:follow:{r['follow_id']}"
        if ref.rstrip() in seen:
            continue
        seen.add(ref.rstrip())
        urls = split_urls(r["attachment_urls"])
        content = str(r["content"] or "").strip()
        if len(urls) > 1:
            content = (content + "\n" if content else "") + "\n".join(urls[1:])
        rows.append((customer_id, None, customer, str(r["create_by"] or "CRM"), "text", content,
                     urls[0] if urls else "", _stamp(r["follow_time"]), "crm_follow_up", ref))
    if rows:
        conn.executemany(
            "INSERT INTO chat_messages(customer_id, order_id, customer, sender, message_type,"
            " content, attachment_path, sent_at, source, source_ref)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
    added = len(rows)
    order_type = int(conn.execute(_ORDER_TYPE_SQL).fetchone()[0])
    conn.commit()
    bits = [f"跟进记录：CRM 里客户维度 {total} 条，新镜像 {added} 条"]
    if unknown:
        bits.append(f"{unknown} 条对不上本库客户")
    if order_type:
        bits.append(f"另有 {order_type} 条挂在 CRM 销售订单上的，第 2 期再接")
    return "，".join(bits) + "。"
