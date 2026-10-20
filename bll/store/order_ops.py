"""单号与归属：新建单号、把文件 / 任务单 / 沟通记录归到某个单号名下。

定位（2026-09-04 用户第 3、4 条）
--------------------------------
「概况、订单、图纸、聊天记录都应该绑定单号，能一起筛选」「单号由 AI 生成，现在先默认
一个逻辑，后续补充」。ERPF 里「单号」= orders.contract_no（合同号 / 订单号，见
CONVENTIONS），所有单据靠它连接：files.order_id / task_sheets.order_id /
material_lists.order_id / contracts.order_id / chat_messages.order_id。

口径
----
- **出号规则在 config/app.yaml 的 order_no 段**（铁律 4）：前缀 + 日期 + 流水，
  同一天流水递增；库里已有同号就继续加一，绝不撞号。日后 AI 出号也必须落在这条规则里：
  AI 只能**提议**单号（传 contract_no 进来），最终仍走 create_order 的校验与去重。
- **JX 号只采用不生成（2026-09-05 拍板）**：真实生产订单号 `JX+YYMMDD+3 位` 由外部 LKD ERP 出
  （见 docs/锦绣前程综合管理系统_结构说明.md 第四、七节）。命中 `order_no.external_pattern`
  的号，必须在本库（任务单号、已采用的订单）里查得到才允许当 contract_no（2026-10-14 起不再去查
  综合管理系统的表，见 `external_order_exists`）；
  `generate_order_no` 只出临时号（缺省前缀 LS），配置若把前缀改成会撞 JX 形态的值，直接拒绝出号。
- **按任务单号采用订单（`adopt_order`）只碰本库**：2026-10-14 从 `bll/erp_link/orders.py` 挪来
  （那个包随若依弃用整个删了，导入任务单时按 JX 号挂单 / 建单这件事从来不碰若依的表，留着）。
- create_order 顺手给客户建档（upsert_customer），保证客户名册里有它。
- 归属操作只改 order_id 一列，不动任何内容；取消归属 = order_id 置空。
- 本模块**没有删除**：删除集中在 bll/store/deletes.py，AI 工具够不着（用户第 6 条）。
"""

from __future__ import annotations

import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime

from bll import clock
from bll.config import load_app_config

_DEFAULT_RULE = {"prefix": "LS", "date_format": "%y%m%d", "seq_digits": 3, "separator": "",
                 "external_pattern": r"^JX\d{9}$", "lock_timeout_s": 5}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: 归属对象 → (表名, 中文)
_BIND_TABLES = {
    "file": ("files", "文件"),
    "chat_message": ("chat_messages", "沟通记录"),
}


# ---------------------------------------------------------------- 出号

def order_no_rule() -> dict:
    """现读 config/app.yaml 的 order_no；缺失或写坏回落缺省。"""
    try:
        raw = load_app_config().get("order_no")
    except Exception:  # noqa: BLE001 - 配置坏了不该拦住接单
        raw = None
    rule = dict(_DEFAULT_RULE)
    if isinstance(raw, dict):
        for key in rule:
            if raw.get(key) is not None:
                rule[key] = raw[key]
    try:
        rule["seq_digits"] = max(1, int(rule["seq_digits"]))
    except (TypeError, ValueError):
        rule["seq_digits"] = _DEFAULT_RULE["seq_digits"]
    rule["prefix"] = str(rule["prefix"] or "")
    rule["separator"] = str(rule["separator"] or "")
    rule["date_format"] = str(rule["date_format"] or _DEFAULT_RULE["date_format"])
    rule["external_pattern"] = str(rule["external_pattern"] or _DEFAULT_RULE["external_pattern"])
    return rule


def _external_re(rule: dict | None = None) -> re.Pattern | None:
    pattern = (rule or order_no_rule())["external_pattern"]
    try:
        return re.compile(pattern)
    except re.error:
        return re.compile(_DEFAULT_RULE["external_pattern"])


def is_external_order_no(contract_no: str) -> bool:
    """这个号是不是 ERP 出的形态（JX+YYMMDD+3 位）。是的话只能采用、不能编。"""
    text = (contract_no or "").strip()
    return bool(text) and _external_re().match(text) is not None


def external_order_exists(conn: sqlite3.Connection, contract_no: str) -> bool:
    """ERP 形态的单号在本库里查不查得到：已采用的订单（合同号或记下的 ERP 号）、
    任务单号（JX…​.1 去掉后缀就是订单号）。查不到返回 False——JX 号只采用不生成，查不到就不放行。

    **2026-10-14 行为变化**（用户「若依相关的都可以删了」）：此前查完本库还会去综合管理系统（若依）的
    班组订单表与补片表（`tb_hrmpdteam_order` / `tb_api_erp_bupian`）里查一遍，那边有就放行
    （`bll/erp_link/orders.external_order_exists_remote`）。若依 2026-10-09 起弃用，那一半连同
    `bll/erp_link` 整个删了：**从此「ERP 出号形态的号」只认本库里查得到的**——要拿一个 JX 号建单或
    换号，先把带这个号的生产任务单导进来（导入时会按任务单号自动采用 / 挂上那一单，见 `adopt_order`）。
    没共库的厂（明之言测试版那种）原先那一半本来就查不到，行为不变。
    """
    no = (contract_no or "").strip()
    if not no:
        return False
    if conn.execute(
            "SELECT 1 FROM orders WHERE contract_no = ? OR external_order_no = ?",
            (no, no)).fetchone() is not None:
        return True
    return conn.execute(
        "SELECT 1 FROM task_sheets WHERE task_no = ? OR task_no LIKE ?",
        (no, no + ".%")).fetchone() is not None


def generate_order_no(conn: sqlite3.Connection, when: datetime | None = None) -> str:
    """临时号：前缀 + 日期 + 流水。同前缀同日期的流水从 001 起，跳过库里已有的。

    出来的号若命中 ERP 单号形态就拒绝（配置把 prefix 改成 JX 之类会撞号），绝不生成 JX。
    """
    rule = order_no_rule()
    when = when or clock.now()
    try:
        stamp = when.strftime(rule["date_format"])
    except (ValueError, TypeError):
        stamp = when.strftime(_DEFAULT_RULE["date_format"])
    base = f"{rule['prefix']}{rule['separator']}{stamp}"
    existing = {str(r[0]) for r in conn.execute(
        "SELECT contract_no FROM orders WHERE contract_no LIKE ?", (base + "%",))}
    ext = _external_re(rule)
    n = 1
    while True:
        candidate = f"{base}{n:0{rule['seq_digits']}d}"
        if ext.match(candidate):
            raise ValueError(
                f"临时合同号规则出的号「{candidate}」与 ERP 合同号形态撞上了，JX 号只能由 ERP 出。")
        if candidate not in existing:
            return candidate
        n += 1


#: 补号撞号时最多重试几次（并发下另一台机器抢走了同一个号）
_ASSIGN_TRIES = 20

#: 发号的跨机器互斥锁名（MySQL 命名咨询锁；同一个库里唯一即可）
_NUMBER_LOCK = "erpf_assign_order_no"


@contextmanager
def _number_lock(conn):
    """把「查下一个流水号 → 写进去」这一段**跨机器**串行化。产出「拿到没拿到」。

    为什么必须有（2026-09-12 查真库查出来的）
    ----------------------------------------
    `generate_order_no` 是**先读后写**：先查库里同前缀已有的号、取下一个流水，再 UPDATE。
    两台机器同时刷接单页时，两边都读到「今天还没有 001」，于是给两张不同的单写下同一个号。

    真库上兜不住这件事：`erpf_orders` 只有 `idx_orders_contract`（`non_unique=1`），
    CLAUDE.md 里说的那条 `idx_orders_contract_uniq` **根本没建**，而 `erpf_app`
    只有 `erpf_*` 的 DML、**没有 INDEX 权限**（2026-09-12 SHOW GRANTS 实查），
    自己建不了。函数末尾那句「写完再查有没有撞号」在 REPEATABLE READ 下也看不见
    对方尚未提交的行，同样挡不住。

    所以用 MySQL 的命名咨询锁 `GET_LOCK`：任何账号都能用、不需要 DDL、
    连接一断自动释放（客户端崩了不会在库上留下死锁）。

    三条口径：
    - **拿不到锁不拦着发号**：超时就退回原先的「重试 + 自查」往下走，并如实记一笔。
      接单页刷不出来，比偶发重号严重得多。
    - **SQLite 上直接放行**：没有 GET_LOCK，而单机单文件的写事务本身是串行的。
    - 这把锁是**补位不是替代**：唯一索引才是最终保障，管理员建上之后它就只省几次重试。
      建索引的 DDL 见 `tools/db_migrate_to_mysql.py --check` 与 `docs/共库唯一索引_交给管理员.md`。
    """
    from bll.store import dbapi

    if not dbapi.is_mysql(conn):
        yield False
        return

    timeout = _lock_timeout()
    got = False
    try:
        row = conn.execute("SELECT GET_LOCK(?, ?) AS g", (_NUMBER_LOCK, timeout)).fetchone()
        got = bool(row is not None and row["g"])
    except Exception as exc:  # noqa: BLE001 - 锁拿不到不该拦住接单页
        print(f"[order_ops] 取发号锁出错（改走重试兜底）：{exc!r}", file=sys.stderr, flush=True)
    if not got:
        print(f"[order_ops] {timeout}s 内没拿到发号锁，这一次靠重试与自查兜底",
              file=sys.stderr, flush=True)
    try:
        yield got
    finally:
        if got:
            try:
                conn.execute("SELECT RELEASE_LOCK(?)", (_NUMBER_LOCK,))
            except Exception as exc:  # noqa: BLE001 - 连接断了库会自己放，不必惊动用户
                print(f"[order_ops] 释放发号锁出错（连接断开时库会自动释放）：{exc!r}",
                      file=sys.stderr, flush=True)


def _lock_timeout() -> int:
    """等发号锁等几秒。配置在 config/app.yaml 的 `order_no.lock_timeout_s`（铁律 4）。"""
    try:
        value = int(order_no_rule().get("lock_timeout_s"))
    except (TypeError, ValueError):
        return int(_DEFAULT_RULE["lock_timeout_s"])
    return value if value >= 0 else int(_DEFAULT_RULE["lock_timeout_s"])



def assign_order_no(conn: sqlite3.Connection, order_id: int, *,
                    when: datetime | None = None, commit: bool = True) -> str:
    """给一张**还没有合同号**的订单补一个临时号（LS…）。已经有号的原样返回，一个字都不动。

    为什么要有它（2026-09-11 用户第 1 条「如果没有单号，则自动添加一个 LS 单号」）
    ------------------------------------------------------------------------------
    没有号的单是系统里最难伺候的一类：它填不进检索栏的合同号框，于是换号 / 填单据号 /
    删除 / 导出全都只能靠「在订单表里点中那一行」这条旁路（2026-09-08 才补上的），
    归档目录也没有第三层可命名。而合同回传、插件送进来的文件又天天造出这种单。
    补一个临时号就把这一整类麻烦从根上去掉——号本来就是占位用的，客户确认后
    `rename_order_no` 换成 ERP 的 JX 号即可，名下资料一条不动。

    **一号一单（用户原话「此号必须 one-to-one」）**：号由 `generate_order_no` 在库里现查现出，
    写入时带 `contract_no = ''` 条件——已经被别人补过号的行一行都改不着；库层还有
    `idx_orders_contract_uniq` 兜住并发（两台机器同时出同一个号时后写的那个撞 IntegrityError，
    这里换下一个号重试）。老库没有那个唯一索引，故写完再自查一遍，撞上就退回去换号。
    """
    from bll.store import changelog, dbapi

    row = conn.execute("SELECT contract_no FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的订单。")
    old = str(row["contract_no"] or "").strip()
    if old:
        return old

    with _number_lock(conn):
        for _ in range(_ASSIGN_TRIES):
            candidate = generate_order_no(conn, when)
            try:
                cur = conn.execute(
                    "UPDATE orders SET contract_no = ?, updated_at = datetime('now', '+8 hours')"
                    " WHERE id = ? AND contract_no = ''", (candidate, int(order_id)))
            except dbapi.IntegrityError:
                continue                     # 号被别的机器抢了；这一行还是空的，换下一个号
            if not int(cur.rowcount or 0):
                # 一行都没改着 = 别人刚给它补上了号：以库里的为准，绝不覆盖
                again = conn.execute("SELECT contract_no FROM orders WHERE id = ?",
                                     (int(order_id),)).fetchone()
                return str((again["contract_no"] if again is not None else "") or "")
            dup = conn.execute("SELECT id FROM orders WHERE contract_no = ? AND id <> ?",
                               (candidate, int(order_id))).fetchone()
            if dup is None:
                changelog.record(conn, action="assign_order_no", entity_kind="order",
                                 entity_id=int(order_id), order_id=int(order_id),
                                 field="合同号", new=candidate,
                                 note="没有合同号，自动补了临时号", commit=False)
                if commit:
                    conn.commit()
                return candidate
            # 老库没有唯一索引时才走得到这里：把刚写的退回去，换个号再来
            conn.execute("UPDATE orders SET contract_no = '' WHERE id = ?", (int(order_id),))
        raise ValueError("连着出了好几个临时合同号都和库里已有的号撞上了，没有补号。")


def assign_missing_order_nos(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    """把库里所有没有合同号的单补上临时号。返回 [(order_id, 新号)]，本来就有号的不在里面。

    插件（erp-assistant）与老数据是直接写库的，走不到 `stores.upsert_order` 那个钩子，
    所以接单页每次刷新都顺手过一遍——补完之后这条查询就再也捞不到行，代价是一次索引查询。
    单条补号失败不拦其余的（如实跳过，细节进 stderr）。
    """
    from bll.store import dbapi

    ids = [int(r["id"]) for r in conn.execute(
        "SELECT id FROM orders WHERE contract_no = '' ORDER BY id").fetchall()]
    out: list[tuple[int, str]] = []
    for oid in ids:
        try:
            no = assign_order_no(conn, oid)
        except (ValueError, *dbapi.Error) as exc:
            print(f"[order_ops] 第 {oid} 单补合同号失败：{exc!r}", file=sys.stderr, flush=True)
            continue
        if no:
            out.append((oid, no))
    return out


# ---------------------------------------------------------------- 新建 / 查询

def find_order(conn: sqlite3.Connection, contract_no: str) -> dict | None:
    contract_no = (contract_no or "").strip()
    if not contract_no:
        return None
    row = conn.execute("SELECT * FROM orders WHERE contract_no = ? ORDER BY id LIMIT 1",
                       (contract_no,)).fetchone()
    return dict(row) if row is not None else None


def find_order_by_any_no(conn: sqlite3.Connection, text: str) -> dict | None:
    """按「单号」或「单据号」精确找一单（2026-09-07：单据号与单号一一对应，拿着哪个号都能找到）。
    先按单号，再按单据号（小写 s 也认）。找不到返回 None，不猜。"""
    text = (text or "").strip()
    if not text:
        return None
    hit = find_order(conn, text)
    if hit is None:
        row = conn.execute("SELECT * FROM orders WHERE doc_no = ? ORDER BY id LIMIT 1",
                           (normalize_doc_no(text),)).fetchone()
        hit = dict(row) if row is not None else None
    # 只看已确认文件夹的账号（2026-10-20，bll/auth/limits.py）：他看不见的那一单当找不到——只有 AI 工具用这个函数，
    # 话由 `missing_order_said` 说（说的是「不在你能看的范围里」，不说「库里没有」）。查重用的 `find_order` 不筛
    from bll.auth import limits

    if hit is not None and not limits.order_visible(hit.get("status")):
        return None
    return hit


def missing_order_said(conn: sqlite3.Connection, text: str, tail: str = "") -> str:
    """`find_order_by_any_no` 找不到时说的那句：真没有就说没有；有、但这个账号看不见就照实说不在范围里（2026-10-20）。"""
    text = (text or "").strip()
    from bll.auth import limits

    if limits.confirmed_only():
        hit = find_order(conn, text)
        if hit is None:
            row = conn.execute("SELECT id FROM orders WHERE doc_no = ? LIMIT 1", (normalize_doc_no(text),)).fetchone()
            hit = row is not None
        if hit:
            return f"合同号或单据号「{text}」那一单不在你能看的范围里（只看已确认的订单文件夹）{tail}"
    return f"没有找到合同号或单据号「{text}」{tail}"


def create_order(conn: sqlite3.Connection, *, customer: str, project_name: str = "",
                 order_date: str = "", delivery_date: str = "",
                 contract_no: str = "") -> tuple[int, str]:
    """新建一个单号。contract_no 留空 = 按默认规则出号。返回 (order_id, 单号)。

    参数不合规抛 ValueError（中文原因）；同号已存在也抛，绝不静默复用。
    只看已确认文件夹的账号不能新建（2026-10-20，`bll/auth/limits.py`：新单是草稿，他自己看不见）——
    闸门在这一处，资源页、首页、眼睛小窗、AI 的 `create_order` 都走它。
    """
    from bll.auth import limits

    if limits.confirmed_only():
        raise ValueError(limits.NEW_FOLDER_SAID + "。")
    customer = (customer or "").strip()
    if not customer:
        raise ValueError("客户名不能为空：合同号要归到某个客户名下。")
    contract_no = (contract_no or "").strip()
    if contract_no and find_order(conn, contract_no) is not None:
        raise ValueError(f"合同号「{contract_no}」已存在。")
    if contract_no and is_external_order_no(contract_no) and not external_order_exists(conn, contract_no):
        raise ValueError(
            f"「{contract_no}」是 ERP 出的合同号形态，但库里的订单和任务单里都没有这个号，"
            "JX 号只能采用、不能编。")
    order_date = (order_date or "").strip() or clock.today_str()
    delivery_date = (delivery_date or "").strip()
    for label, value in (("下单日期", order_date), ("交货日期", delivery_date)):
        if value and not _DATE_RE.match(value):
            raise ValueError(f"{label}不是 YYYY-MM-DD 格式。")
    if not contract_no:
        contract_no = generate_order_no(conn)

    try:
        from bll.sources.store import upsert_customer

        upsert_customer(conn, customer)
    except Exception:  # noqa: BLE001 - 建档失败不该拦住接单
        pass
    from bll.store import dbapi

    try:
        cur = conn.execute(
            "INSERT INTO orders(contract_no, customer, customer_raw, project_name, status,"
            " order_date, delivery_date) VALUES(?,?,?,?,'draft',?,?)",
            (contract_no, customer, customer, (project_name or "").strip(),
             order_date, delivery_date))
    except dbapi.IntegrityError as exc:
        # 合同号库层唯一（2026-09-11）。上面的 find_order 查过一遍了，还能撞上只有一种情况：
        # 另一台机器在这两句之间把同一个号占了。把库的异常翻成中文人话（铁律 6），
        # 界面那层只接 ValueError——不翻的话用户看到的是一个崩溃（口径同 set_doc_no）。
        conn.rollback()
        raise ValueError(
            f"合同号「{contract_no}」刚被别人用掉了，一个号只能对一单。") from exc
    oid = int(cur.lastrowid)
    from bll.store import changelog

    changelog.record(conn, action="create_order", entity_kind="order", entity_id=oid, order_id=oid,
                     field="合同号", new=contract_no, note=f"客户「{customer}」", commit=False)
    conn.commit()
    return oid, contract_no


def adopt_order(conn: sqlite3.Connection, no: str, *, customer: str = "", project_name: str = "",
                order_date: str = "", source: str = "lkd", external_ref: str = "") -> tuple[int, bool]:
    """按单号采用一单：有就补空字段并返回 (id, False)；没有就新建返回 (id, True)。

    调用方：导入生产任务单时按「任务单号去掉 .n 后缀」认出 JX 订单号
    （`bll/sources/importer.adopt_order_for_sheet`）。**只读写本库**：2026-10-14 从
    `bll/erp_link/orders.py` 挪来，那个包随若依弃用整个删了，这件事从来不碰若依的表。
    已有的单只补空着的客户 / 项目 / 下单日期 / ERP 来源，**不覆盖**运营在本程序里改过的值。
    不提交——由调用方连同任务单一起提交。
    """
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


def orders_for_selector(conn: sqlite3.Connection, names: list[str]) -> list[dict]:
    """接单页单号选择器：某客户（names 为空 = 全部）的订单，最近的在前。"""
    clean = [n for n in (names or []) if n and n.strip()]
    conds, params = [], []
    if clean:
        conds.append(f"customer IN ({','.join('?' * len(clean))})")
        params = list(clean)
    # 只看已确认文件夹的账号（2026-10-20，bll/auth/limits.py）：合同号补全、检索栏锁单、「归到合同号」、
    # 首页挑文件夹那扇窗、对话「解析入库挂哪一单」都从这里取，别的状态的单一律不列
    from bll.auth import limits

    if limits.confirmed_only():
        conds.append("status = ?")
        params.append(limits.CONFIRMED)
    where = f" WHERE {' AND '.join(conds)}" if conds else ""
    rows = conn.execute(
        "SELECT id, contract_no, doc_no, customer, project_name, status, order_date, delivery_date"
        f" FROM orders{where} ORDER BY order_date DESC, id DESC", params)
    return [dict(r) for r in rows]


def order_label(order: dict) -> str:
    """选择器里一条的文字：「单号 · 项目（单据号 S…）」——有单据号时带上，凭 S 号也能挑到单。"""
    no = str(order.get("contract_no") or "").strip() or "无合同号"
    project = str(order.get("project_name") or "").strip()
    doc = str(order.get("doc_no") or "").strip()
    text = f"{no} · {project}" if project else no
    return f"{text}（单据号 {doc}）" if doc else text


# ---------------------------------------------------------------- 归属

def _check_order(conn: sqlite3.Connection, order_id: int | None) -> str:
    """order_id 为 None 表示取消归属；否则必须真有这一单。返回单号文字。"""
    if order_id is None:
        return ""
    row = conn.execute("SELECT contract_no FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的合同号。")
    return str(row["contract_no"] or "")


def _bind(conn: sqlite3.Connection, kind: str, order_id: int | None, ids: list[int]) -> str:
    table, zh = _BIND_TABLES[kind]
    no = _check_order(conn, order_id)
    clean = [int(i) for i in ids or []]
    if not clean:
        return f"没有给出要归属的{zh}。"
    holes = ",".join("?" * len(clean))
    cur = conn.execute(f"UPDATE {table} SET order_id = ? WHERE id IN ({holes})",
                       [order_id, *clean])
    # 变更日志（2026-09-07）：每条归属各记一笔，挂在目标单号下（取消归属时 order_id 为空）
    from bll.store import changelog

    action = {"files": "move_file", "task_sheets": "move_task_sheet"}.get(table, f"move_{table}")
    entity = {"files": "file", "task_sheets": "task_sheet"}.get(table, table)
    for i in clean:
        changelog.record(conn, action=action, entity_kind=entity, entity_id=i, order_id=order_id,
                         field="合同号", new=no or "（取消归属）", commit=False)
    conn.commit()
    n = int(cur.rowcount or 0)
    if order_id is None:
        return f"已取消 {n} 条{zh}的合同号归属。"
    return f"已把 {n} 条{zh}归到合同号「{no}」名下。"


def bind_files(conn: sqlite3.Connection, order_id: int | None, file_ids: list[int]) -> str:
    """文件归属**连带它解析出来的内容**一起挂：料单 / 合同 / 任务单的 order_id 同步改。

    否则「把料单文件归到单号」之后订单文书仍然没有明细——files.order_id 与
    material_lists.order_id 是两列，只改一列等于没归。
    """
    no = _check_order(conn, order_id)
    clean = [int(i) for i in file_ids or []]
    if not clean:
        return "没有给出要归属的文件。"
    holes = ",".join("?" * len(clean))
    with conn:
        n_files = int(conn.execute(
            f"UPDATE files SET order_id = ? WHERE id IN ({holes})", [order_id, *clean]).rowcount or 0)
        n_lists = int(conn.execute(
            f"UPDATE material_lists SET order_id = ? WHERE file_id IN ({holes})",
            [order_id, *clean]).rowcount or 0)
        n_contracts = int(conn.execute(
            f"UPDATE contracts SET order_id = ? WHERE file_id IN ({holes}) OR scan_file_id IN ({holes})",
            [order_id, *clean, *clean]).rowcount or 0)
        n_sheets = int(conn.execute(
            f"UPDATE task_sheets SET order_id = ? WHERE file_id IN ({holes})",
            [order_id, *clean]).rowcount or 0)
        # 变更日志（2026-09-07）：每份文件各记一笔（bind_files 不经 _bind，钩子单独放）
        from bll.store import changelog

        for fid in clean:
            changelog.record(conn, action="move_file", entity_kind="file", entity_id=fid,
                             order_id=order_id, field="合同号", new=no or "（取消归属）", commit=False)
    linked = []
    if n_lists:
        linked.append(f"{n_lists} 份料单")
    if n_contracts:
        linked.append(f"{n_contracts} 份合同")
    if n_sheets:
        linked.append(f"{n_sheets} 张任务单")
    tail = f"（连带解析出的 {'、'.join(linked)}）" if linked else ""
    if order_id is None:
        return f"已取消 {n_files} 条文件的合同号归属{tail}。"
    return f"已把 {n_files} 条文件归到合同号「{no}」名下{tail}。"


def bind_chat_messages(conn: sqlite3.Connection, order_id: int | None, ids: list[int]) -> str:
    return _bind(conn, "chat_message", order_id, ids)


def bind_task_sheets(conn: sqlite3.Connection, order_id: int | None, ids: list[int]) -> str:
    """任务单归属走 links.move_task_sheets（明言AI「归到合同号」assign_to_order 走这里；资源页那张任务单表
    连同右键「移动」2026-10-04 随 D2 删了）。不存在的 id 如实点名，不报假成功。"""
    from bll.store.links import move_task_sheets

    _check_order(conn, order_id)
    clean = [int(i) for i in ids or []]
    if not clean:
        return "没有给出要归属的任务单。"
    holes = ",".join("?" * len(clean))
    found = {int(r[0]) for r in conn.execute(
        f"SELECT id FROM task_sheets WHERE id IN ({holes})", clean)}
    missing = [i for i in clean if i not in found]
    if not found:
        return f"没有找到这些任务单（id：{'、'.join(str(i) for i in missing)}）。"
    said = move_task_sheets(conn, [i for i in clean if i in found], order_id)
    if missing:
        said += f" 另有 {len(missing)} 个 id 不存在，没有处理：{'、'.join(str(i) for i in missing)}。"
    return said


# ---------------------------------------------------------------- 改单字段的校验（AI 工具用）

#: 可改字段白名单（与 bll/ai/tools._ORDER_FIELDS 一致）
ORDER_FIELDS = ("status", "order_date", "delivery_date", "project_name", "customer")


def rename_order_no(conn: sqlite3.Connection, order_id: int, new_no: str) -> str:
    """把一单的单号换成另一个。返回中文结果；不合规抛 ValueError（中文）。

    为什么必须有这个（2026-09-06 用户「单号在 ERP 录入前就是选填的」）：订单文书是拿去**换**
    单号的东西——客户确认之前根本没有 JX 号，只能先用临时号（LS）占位。等客户确认、ERP 录入
    出了 JX 号，就靠这个函数把号换过来。

    只动 `orders.contract_no` 这一格：名下的文件、料单、任务单、沟通记录全部靠 `order_id`
    关联，一条都不用改，历史不断。
    JX 形态的新号仍走「只采用不生成」的闸门（`external_order_exists`）：查不到就拒，绝不放行。
    **不许反着来**（JX 换成临时号）——那等于把 ERP 的事实抹掉。
    """
    new_no = (new_no or "").strip()
    if not new_no:
        raise ValueError("新合同号不能为空。")
    row = conn.execute("SELECT contract_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的合同号。")
    old = str(row["contract_no"] or "")
    if new_no == old:
        return f"合同号还是「{old}」，没有改动。"
    if find_order(conn, new_no) is not None:
        raise ValueError(f"合同号「{new_no}」库里已经有了，换不过去。")
    external = is_external_order_no(new_no)
    if external and not external_order_exists(conn, new_no):
        raise ValueError(
            f"「{new_no}」是 ERP 出号的形态，但库里的订单和任务单里都查不到这个号。")
    if is_external_order_no(old) and not external:
        raise ValueError(
            f"「{old}」是 ERP 出的号，不能换回临时号——那会把 ERP 的事实抹掉。")
    from bll.store import dbapi

    try:
        if external:
            conn.execute(
                "UPDATE orders SET contract_no = ?, external_order_no = ?, source = 'lkd',"
                " updated_at = datetime('now', '+8 hours') WHERE id = ?",
                (new_no, new_no, int(order_id)))
        else:
            conn.execute(
                "UPDATE orders SET contract_no = ?, updated_at = datetime('now', '+8 hours')"
                " WHERE id = ?", (new_no, int(order_id)))
    except dbapi.IntegrityError as exc:
        # 见 create_order 里同样的注释：库层唯一索引兜住并发撞号，这里翻成中文人话
        conn.rollback()
        raise ValueError(
            f"合同号「{new_no}」刚被别人用掉了，一个号只能对一单。") from exc
    from bll.store import changelog

    changelog.record(conn, action="rename_order", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="合同号", old=old, new=new_no, commit=False)
    conn.commit()
    # 归档目录以单号命名（客户/项目/单号）：换号后目录跟着改名并回写 files.archive_path，
    # 否则「打开订单文件夹」找不到、之后导入的文件另起一个目录，一单被拆成两个文件夹（2026-09-07 审计）
    moved = _move_archive_dir(conn, int(order_id), str(row["customer"] or ""),
                              str(row["project_name"] or ""), old, new_no)
    tail = "（已记为 ERP 出的号）" if external else ""
    return f"合同号已从「{old}」换成「{new_no}」{tail}，名下的资料一条都没动{moved}。"


def _move_archive_dir(conn: sqlite3.Connection, order_id: int, customer: str, project: str,
                      old_no: str, new_no: str) -> str:
    """把 客户/项目/旧单号 目录整体搬到 客户/项目/新单号，并按前缀改写该单名下 files.archive_path。
    目录不存在 = 没归过文件，什么都不做。搬失败**不抛**（单号已经换成功了），只在文案里如实说。"""
    import shutil

    from bll.sources.importer import archive_dir_for

    old_dir = archive_dir_for(customer, project, old_no)
    new_dir = archive_dir_for(customer, project, new_no)
    if not old_dir.is_dir():
        return ""
    if new_dir.exists():
        return f"；旧目录 {old_dir} 没有搬，因为 {new_dir} 已存在"
    try:
        new_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_dir), str(new_dir))
    except OSError as exc:
        return f"；归档目录 {old_dir} 没有改名（{exc.strerror or exc}）"
    old_prefix, new_prefix = str(old_dir), str(new_dir)
    rows = conn.execute("SELECT id, archive_path FROM files WHERE order_id = ? AND archive_path <> ''",
                        (int(order_id),)).fetchall()
    n = 0
    for r in rows:
        p = str(r["archive_path"] or "")
        if p.startswith(old_prefix):
            conn.execute("UPDATE files SET archive_path = ? WHERE id = ?",
                         (new_prefix + p[len(old_prefix):], int(r["id"])))
            n += 1
    conn.commit()
    return f"；归档目录已改名为「{new_dir.name}」（{n} 份文件路径同步更新）"


#: 单据号形态：S 打头（2026-09-07 用户「是 s 打头的单据号」），后面字母数字与 - _ / .
_DOC_NO_RE = re.compile(r"^[Ss][A-Za-z0-9\-_/.]{1,49}$")


def normalize_doc_no(text: str) -> str:
    """去空白、整串大写（ERP 单据号是编号不是自由文本；SQLite 比较区分大小写而 MySQL 缺省不区分，
    不统一的话同一份代码两端结果不同——2026-09-07 审计）。不是 S 打头的原样返回，交给校验去拒。"""
    t = (text or "").strip()
    return t.upper() if t[:1] in ("s", "S") else t


def set_doc_no(conn: sqlite3.Connection, order_id: int, doc_no: str) -> str:
    """填 / 改 / 清一单的单据号（ERP 给的 S 打头号，与 JX 号是两套；用户第 2、8 条）。
    返回中文结果；不合规抛 ValueError（中文）。改动进变更日志。清空传空串。"""
    from bll.store import changelog

    new_no = normalize_doc_no(doc_no)
    if new_no and not _DOC_NO_RE.match(new_no):
        raise ValueError(f"单据号「{doc_no}」不合形态：要 S 打头，后面是字母数字（可含 - _ / .）。")
    row = conn.execute("SELECT contract_no, doc_no FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的合同号。")
    old = str(row["doc_no"] or "")
    if new_no == old:
        return f"单据号还是「{old or '（空）'}」，没有改动。"
    if new_no:
        dup = conn.execute("SELECT contract_no FROM orders WHERE doc_no = ? AND id <> ?",
                           (new_no, int(order_id))).fetchone()
        if dup is not None:
            raise ValueError(f"单据号「{new_no}」已经挂在合同号「{dup['contract_no']}」上了，一个单据号只能对一单。")
    from bll.store import dbapi

    try:
        conn.execute("UPDATE orders SET doc_no = ?, updated_at = datetime('now', '+8 hours')"
                     " WHERE id = ?", (new_no, int(order_id)))
    except dbapi.IntegrityError as exc:
        # 库层唯一索引兜住并发撞号（另一台机器刚把同一个 S 号挂到别的单上）；说人话（铁律 6）
        conn.rollback()
        raise ValueError(f"单据号「{new_no}」刚被挂到另一单上了，一个单据号只能对一单。") from exc
    changelog.record(conn, action="set_doc_no", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="单据号", old=old, new=new_no, commit=False)
    conn.commit()
    if not new_no:
        return f"合同号「{row['contract_no']}」的单据号「{old}」已清掉。"
    return f"合同号「{row['contract_no']}」的单据号已记为「{new_no}」" + (f"（原为「{old}」）" if old else "") + "。"


def status_code(value: str) -> str:
    """订单状态：码（draft…）或中文名（草稿…）→ 码；认不出回空串。状态的名册只在 `bll/widgets/card_text.STATUS_ZH` 一处。"""
    from bll.widgets.card_text import STATUS_ZH

    v = str(value or "").strip()
    if v.lower() in STATUS_ZH:
        return v.lower()
    return next((code for code, zh in STATUS_ZH.items() if zh == v), "")


def set_status(conn: sqlite3.Connection, order_ids, status: str, *, actor: str = "") -> str:
    """改一单或几单的状态（2026-10-12 用户「订单文件夹中的状态一栏现在没法调，需要有个地方调」）。

    `orders.status` 原先只在建单时写一次 'draft'，界面上没有任何入口改它，唯一的写法是 AI 的 `update_order_field`
    （不核值、不记日志）。这里只收 `STATUS_ZH` 里的五个（码或中文名都认），认不出抛中文 ValueError；
    每一单改动记一笔变更日志——动作沿用 `update_order_field`（0.10～0.12 的「更改记录」认得它、翻得出中文），
    字段「状态」、改前改后写中文。本来就是这个状态的不写、不记。一次 commit。返回中文结果。
    """
    from bll.store import changelog
    from bll.store.stores import chunks, holes
    from bll.widgets.card_text import STATUS_ZH

    code = status_code(status)
    if not code:
        raise ValueError(f"状态「{status}」认不出，只有：{'、'.join(STATUS_ZH.values())}。")
    ids = list(dict.fromkeys(int(i) for i in (order_ids or [])))
    if not ids:
        raise ValueError("没有指定哪一单。")
    rows: dict = {}
    for part in chunks(ids):
        for r in conn.execute(f"SELECT id, contract_no, status FROM orders WHERE id IN ({holes(len(part))})", part):
            rows[int(r["id"])] = r
    changed = [i for i in ids if i in rows and str(rows[i]["status"] or "") != code]
    for part in chunks(changed):
        conn.execute(f"UPDATE orders SET status = ?, updated_at = datetime('now', '+8 hours')"
                     f" WHERE id IN ({holes(len(part))})", [code, *part])
    for i in changed:
        before = str(rows[i]["status"] or "")
        changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=i, order_id=i,
                         field="状态", old=STATUS_ZH.get(before, before), new=STATUS_ZH[code],
                         actor=actor, commit=False)
    conn.commit()
    zh = STATUS_ZH[code]
    missing = len(ids) - len(rows)
    if len(ids) == 1:
        if missing:
            raise ValueError(f"没有 id 为 {ids[0]} 的合同号。")
        row = rows[ids[0]]
        no = str(row["contract_no"] or "") or "（还没有合同号）"
        if not changed:
            return f"合同号「{no}」的状态本来就是「{zh}」，没有改动。"
        before = str(row["status"] or "")
        return f"合同号「{no}」的状态已改成「{zh}」（原为「{STATUS_ZH.get(before, before) or '未提供'}」）。"
    said = f"{len(changed)} 单的状态改成了「{zh}」"
    same = len(rows) - len(changed)
    if same:
        said += f"，{same} 单本来就是「{zh}」"
    if missing:
        said += f"，{missing} 单已经不在库里了"
    return said + "。"


def validate_order_field(field: str, value: str) -> str:
    """改订单某字段前的确定性校验。返回空串 = 合法；否则是中文原因。

    日期必须 YYYY-MM-DD；客户名不能抹空（它是所有单据的连接键）。
    """
    field = (field or "").strip()
    value = (value or "").strip()
    if field not in ORDER_FIELDS:
        return f"字段「{field}」不允许改（可改：{'、'.join(ORDER_FIELDS)}）"
    if field in ("order_date", "delivery_date") and value and not _DATE_RE.match(value):
        return f"{field} 必须是 YYYY-MM-DD 格式（给的是「{value}」）"
    if field == "customer" and not value:
        return "客户名不能改成空——它是这一单所有单据的连接键"
    if field == "status" and not status_code(value):
        # 2026-10-12：原先写什么都进库，界面上就会摆一个认不出的英文码
        from bll.widgets.card_text import STATUS_ZH

        return f"状态「{value}」认不出，只有：{'、'.join(STATUS_ZH.values())}"
    return ""
