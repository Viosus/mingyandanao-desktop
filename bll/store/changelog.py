# -*- coding: utf-8 -*-
"""变更日志：订单与文件的每一次变动记一行（2026-09-07 用户第 6 条「更改记录查看（log）」）。

口径
----
- **只追加**：不改、不删（删除口径里唯一的例外——它是留证据的）。AI 工具没有写它的入口。
- 记什么：建号 / 换号 / 填单据号 / 删单、导入 / 删除 / 移动文件、改单据类型、本地编辑后回传云端、
  导出订单、任务单归属 / 删除、收件箱补答；规则库里驳回待确认的规则提议、收件规则的每一次新增 / 修改 /
  状态变化 / 删除（实体 = 知识库条目，2026-10-04）。每条：时间、谁（登录账号@机器；单机模式是 本机@机器）、
  动作、对象（文件 / 订单 / 任务单）与其 id、所属单号 id、字段、改前、改后、备注。
- `record()` **绝不抛**：日志写失败只进 stderr，不能把业务操作拦下来（日志是旁路，不是闸门）。
  缺省自己 commit——它总是在业务操作末尾调；要并进调用方事务就传 commit=False。
- 界面「更改记录」页签按当前单 / 当前客户的订单集合看，倒序；`describe()` 把一行翻成中文人话。
"""

from __future__ import annotations

import os
import socket
import sqlite3
import sys

#: 动作 → 中文（描述与页签显示用）。新增动作记得补这里，否则显示英文原码。
ACTION_ZH = {
    # 2026-10-23 起一单只有订单号（JX 号）：新建一单、填 / 改订单号、从老数据里认出订单号。
    # 老动作（rename_order / assign_order_no / set_doc_no）新代码不再记，老行照常翻得出中文
    "create_order": "新建订单",
    "set_order_no": "填订单号",
    "migrate_order_no": "认出订单号",
    "rename_order": "换合同号",
    "assign_order_no": "自动补合同号",
    "set_doc_no": "填单据号",
    "delete_order": "删除订单",
    "import_file": "导入文件",
    # 2026-10-14：库里已登记的文件重新解析入库（明言AI 的 file_parse，`bll/sources/reparse.parse_registered`）
    "parse_file": "解析入库",
    "delete_file": "删除文件",
    "move_file": "文件归到订单",
    "set_doc_kind": "改单据类型",
    "sync_cloud": "回传云端",
    "export_order": "导出订单",
    "move_task_sheet": "任务单归到订单",
    "delete_task_sheet": "删除任务单",
    "update_order_field": "改订单字段",
    # 2026-10-14 报价页「删除选中」与明言AI 的 price_rows_delete（`bll/pricing/engine.delete_price_rows`，只给管理员）：
    # 字段 = 单价 / 另加的费用 / 加工费（2026-12-06 以前记的是「价目行」「加价规则」）、改前 = 配置或名称（不记单价，更改记录谁都看得到）
    "delete_price_row": "删除约定价条目",
    # 2026-12-06 约定价能改已有的一条了（`bll/pricing/books.update_item` / `update_rule` / `update_book`，要「维护价格」）：
    # 字段 = 改了哪几格的名字、改前 = 配置或名字；同样不记价钱
    "update_price_row": "改约定价条目",
    "update_price_book": "改价目表",
    # 2026-10-21 独立报价功能（`bll/quote/service.py`）。**不记价钱**（更改记录谁都看得到）：字段 = 改的是哪一格，
    # 改前改后留空；价钱在那一版的计算明细里，按看价权限看
    "quote_create": "新建报价单",
    "quote_version_save": "存报价单版本",
    "quote_param_change": "报价单本单改动",
    "quote_confirm_item": "确认报价条目",
    "quote_to_order": "报价单转订单",
    "quote_delete": "删除报价单",
    "inbox_answer": "收件箱补答",
    # 2026-10-25 收件箱认客户名（`bll/inbox/customer_link`）：对不上档案自动建档（字段 = 客户名称）、简写记成别名（字段 = 别名）
    "create_customer": "新建客户档案",
    "customer_alias": "记客户别名",
    # 2026-12-03 审单详情认出客户之后，客户资料里空着的税号、开户行、账号、地址、电话从审单详情补（字段 = 哪一格、改后 = 补的值）
    "customer_fill": "补客户资料",
    # 2026-11-02 外协（`bll/store/file_shares`）：把这一单里几份文件发给外协人员 / 收回（字段 = 外协可见、改后 = 发给了谁、note = 几份文件）
    "share_files": "发给外协",
    "unshare_files": "收回外协可见",
    # 2026-10-04：驳回一条待确认的规则提议（字段 = 标题、改后 = 正文）。2026-10-05：原先「别的电脑迁移旧规则时
    # 按正文跳过」的那个读者随迁移删了（D14）；现在读这几笔的是收件箱 `bll/inbox/answers._gone_fate` 与更改记录
    "kb_rule_reject": "驳回规则提议",
    # 2026-10-04 收件规则（`bll/rules/store.INBOX_ACTIONS`，2026-10-09 起；动作名没变）：每一次新增、修改、状态变化、删除各记一笔，
    # 字段 = 标题、改后 = 正文、修改时改前 = 原正文（确认之后「谁改的」那一格就换成了确认的人，这一份留得住）
    "kb_inbox_rule_add": "新增收件规则",
    "kb_inbox_rule_edit": "改收件规则",
    "kb_inbox_rule_confirm": "确认收件规则",
    "kb_inbox_rule_hide": "关掉收件规则",
    "kb_inbox_rule_pending": "收件规则退回待确认",
    "kb_inbox_rule_delete": "删除收件规则",
    # 2026-10-14 收件检查项（`bll/rules/store.ITEM_ACTIONS`）：这家厂自己加的检查项、停用随程序发的检查项
    "kb_inbox_item_add": "新增收件检查项",
    "kb_inbox_item_edit": "改收件检查项",
    "kb_inbox_item_confirm": "确认收件检查项",
    "kb_inbox_item_hide": "关掉收件检查项",
    "kb_inbox_item_pending": "收件检查项退回待确认",
    "kb_inbox_item_delete": "删除收件检查项",
    # 收件箱这一单的两种人工判断（「这一单不算缺」「这一单还是要问」，2026-10-04）照旧记 inbox_answer、用备注分
    # （`bll/inbox/answers._LOGGED`）：另起动作码的话，0.10～0.12 的「更改记录」翻不出、把原码摆给人看
    # 2026-12-02 车间草稿本（`bll/shop/store`）：改车间名单（字段 = 账号、改后 = 工序 / 排单 / 停用）。
    # 任务单的下发、撤回、完工挂在订单上，照旧记 update_order_field（字段 = 车间任务单 JX….n），老客户端翻得出中文
    "shop_crew_set": "改车间名单",
    # 2026-12-13 项目文件夹（`bll/projects`）：一份框架合同下面挂几批订单文件夹。实体 project = 项目，
    # project_batch = 挂进项目的一批（编号 = 那个订单文件夹）
    "project_create": "新建项目",
    "project_set": "改项目",
    "project_link": "挂进项目",
    "project_unlink": "移出项目",
    "project_batch_set": "改批次",
    "project_line_set": "改批次的行",
    "project_statement": "出对账单",
}

# 2026-10-09 规则中心：AI 规则（含收件规则）的每一笔记在实体「规则」上，编号 = 规则中心的身份编号
# （`bll/rules/store`）；老的几笔照旧是「知识库条目」，编号是当时 knowledge_pages 的行号
ENTITY_ZH = {"order": "订单", "file": "文件", "task_sheet": "任务单", "knowledge_page": "知识库条目", "rule": "规则",
             # 2026-12-02 车间草稿本：一张车间任务单（编号 = shop_sheets.id）、车间名单里的一个账号
             "shop_sheet": "车间任务单", "shop_crew": "车间名单",
             "project": "项目", "project_batch": "项目批次"}


def actor_name() -> str:
    """登录账号@机器名；没登录（单机模式）用 本机@机器名。不抛。

    网页版（2026-10-26，`bll/context.py`）绑了请求上下文时是「账号@网页」：服务器的机器名对看记录的人没有意思。"""
    try:
        from bll.context import current

        ctx = current()
    except Exception:  # noqa: BLE001 - 取不到上下文就当没有，照旧
        ctx = None
    if ctx is not None:
        return ctx.actor_text()
    host = ""
    try:
        host = socket.gethostname()
    except OSError:
        host = ""
    user = ""
    try:
        from bll.auth.service import current_identity

        user = str(current_identity().username or "")
    except Exception:  # noqa: BLE001 - 认证模块不可用时退回系统账号
        user = ""
    if not user:
        try:
            user = os.getlogin()
        except OSError:
            user = os.environ.get("USERNAME") or os.environ.get("USER") or "本机"
    return f"{user}@{host}" if host else user


def record(conn: sqlite3.Connection, *, action: str, entity_kind: str,
           entity_id: int | None = None, order_id: int | None = None,
           field: str = "", old: object = "", new: object = "", note: str = "",
           actor: str = "", commit: bool = True) -> None:
    """写一行变更。绝不抛：失败只打印到 stderr。"""
    try:
        conn.execute(
            "INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id,"
            " field, old_value, new_value, note) VALUES(?,?,?,?,?,?,?,?,?)",
            (actor or actor_name(), str(action or ""), str(entity_kind or ""),
             int(entity_id) if entity_id is not None else None,
             int(order_id) if order_id is not None else None,
             str(field or ""), "" if old is None else str(old), "" if new is None else str(new),
             str(note or "")))
        if commit:
            conn.commit()
    except Exception as exc:  # noqa: BLE001 - 日志是旁路，不能拦业务
        print(f"[changelog] 写变更日志失败 {action}/{entity_kind}/{entity_id}: {exc!r}",
              file=sys.stderr, flush=True)


def list_changes(conn: sqlite3.Connection, *, order_id: int | None = None,
                 order_ids: list[int] | tuple[int, ...] | None = None,
                 limit: int = 300, hidden_orders: str = "") -> list[dict]:
    """按单号（或单号集合）取变更，倒序。都不给 = 全库最近 N 条。
    `hidden_orders`：这几单的记录不列（一个编号子查询，`limits.private_hidden_sub` 交的「别人不公开的文件夹」，2026-12-08）；
    没挂单的记录照列。"""
    conds: list[str] = []
    params: list = []
    if hidden_orders:
        conds.append(f"(order_id IS NULL OR order_id NOT IN ({hidden_orders}))")
    if order_id is not None:
        conds.append("order_id = ?")
        params.append(int(order_id))
    elif order_ids is not None:
        ids = [int(i) for i in order_ids]
        if not ids:
            return []
        conds.append(f"order_id IN ({','.join('?' * len(ids))})")
        params += ids
    where = f" WHERE {' AND '.join(conds)}" if conds else ""
    sql = ("SELECT id, at, actor, action, entity_kind, entity_id, order_id, field,"
           f" old_value, new_value, note FROM change_log{where} ORDER BY at DESC, id DESC")
    if limit and limit > 0:
        sql += f" LIMIT {int(limit)}"
    out = []
    for r in conn.execute(sql, params):
        row = dict(r)
        row["action_zh"] = action_zh(row)
        row["entity_zh"] = ENTITY_ZH.get(str(row.get("entity_kind") or ""), str(row.get("entity_kind") or ""))
        row["text"] = describe(row)
        out.append(row)
    return out


def action_zh(row: dict) -> str:
    """一行日志的动作叫法。`set_order_no` 一个动作有填 / 改 / 清三种（2026-10-23 放行审：原先改号、清号也都叫「填订单号」），
    「动作」那一列与说明那一格同一份。"""
    action = str(row.get("action") or "")
    if action == "set_order_no" and str(row.get("old_value") or ""):
        return "改订单号" if str(row.get("new_value") or "") else "清订单号"
    return ACTION_ZH.get(action, action)


def describe(row: dict) -> str:
    """一行日志 → 中文人话，如「换单号：LS260907001 → JX260907001」。"""
    action = action_zh(row)
    field = str(row.get("field") or "")
    old = str(row.get("old_value") or "")
    new = str(row.get("new_value") or "")
    note = str(row.get("note") or "")
    bits = [action]
    if field and (old or new):
        bits.append(f"{field}：{old or '（空）'} 改成 {new or '（空）'}")
    elif old or new:
        bits.append(f"{old or '（空）'} 改成 {new or '（空）'}" if old else new)
    if note:
        bits.append(note)
    return "，".join(bits)
