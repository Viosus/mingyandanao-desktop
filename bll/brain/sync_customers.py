# -*- coding: utf-8 -*-
"""明言大脑的客户 → 本机 `customers` 表（2026-09-25 用户拍板「同步进本机表」，2026-09-27 落地）。

为什么要同步
------------
客户页看的是明言大脑服务器上那一份；而合同的甲方落款、报价、AI 的 `get_customer_info` 用的
都是本机库的 `customers` 表——两边一直是两回事（doc 22「本期没做」那一条）。用户拍板：
服务器上的客户**写进**本机表，让那三处用得上；不反向、不自动，客户页上一颗键点了才跑。

合并口径（别改松；2026-09-27 提交前复核改过的几条标了「复核」）
----------------------------------------------------------------
- **对上哪一行**（复核 F1 / F2）：本机表整份读进来做索引，按**归一后的名字**比（去首尾空白、内部
  连续空白收成一个、全角空格也算；`norm_name`，与 `store.customers.create_customer` 同口径）——
  原先 `WHERE name = ?` 拿归一后的名字去比**没归一的存量行**（合同导进来的客户名常带全角空格），
  同一家会另立一行。名字对不上再按 **ERP 编号**（`customer_no`，`bll/store/customers.py` 文件头
  declared 的第二个键，ERP 客户清单导入就按它对）对；再对不上按大小写折叠后的名字对（MySQL 的
  校对本来就不分大小写，SQLite 分——两边都不许另立一行）。同名只认一行。
  名字对上了某一行、而 ERP 编号却属于本机另一行：编号**不写进去**，消息里点名有几家这样。
- **本机没有的新建档**：`source = 'brain'`，`profile_json` 记 `brain_id` / `brain_updated_at` /
  `brain_synced_at`（北京时间 `clock.now_str()`）/ `brain_fields`，`updated_at` 与 `brain_synced_at` 写同一个时刻。
- **本机已有的只补空格**（同 `bll/sources/customers_xlsx.py`「已有档案里人改过的值不覆盖」）：
  本机那一格非空就一个字不动，哪怕服务器上不一样。**人特意清空的格子不回填**（复核 F3）：
  上次同步写下的值（`profile_json.brain_fields`）与这次服务器给的一样、而本机这一格现在是空的
  ——那是人清掉的（`store.customers` 文件头明写清掉一条错的电话是正当的改动），不补，算「本机改过没动」。
  例外只有一种：这一行**是同步建出来的**（`source == 'brain'`）**而且**本机 `updated_at` 仍等于记下的
  `brain_synced_at`、映射的那几格还是上次同步写下的值（时间戳只到秒，同一秒里改一格光看时间戳分不出来），
  这时整行跟服务器走（服务器清空的格子本机也清空，`updated_at` 也刷成这次同步的时刻——「最近修改」
  显示的是同步，不是人）。人在本机改过一格，`updated_at` 就变了，从此只补空格。已有行的 `source` 不改。
- **绝不删**：服务器上没了的客户，本机那一行留着。
- 一行既补了空格又留着本机改过的值，算在「补齐/更新」里（写过东西的那一类），留下的值同样没动。
- **先把服务器整份翻完、再写库**（复核 F4 / F5）：原先边翻页边写、最后一次 commit，一条事务横跨每一次
  HTTP 往返（连接 5 秒 + 读 20 秒），别的连接这期间全是「database is locked」（SQLite 实测；MySQL 是行锁
  等到超时）。现在网络那一段不碰库；写库按 `page_size` 一批一提交，锁只在写那几毫秒里。
  于是：翻页中途取消或服务器出错 → **一个都没写**（取消说「还没开始写」，出错原样抛）；
  写库中途取消（`cancel()` 每批之间问一次）→ 已提交的留着、消息里说清写到哪。
- **服务器上同名客户**（复核 F5，管理员看全员的客户时会有）：整份翻完之后按归一名分组，一组里
  **优先取本机这一行上次记下的那个 `brain_id`**，没记过取先出现的；不这么做的话服务器排序一变，
  本机那一行就在两家之间来回翻。多出来的那几个在消息里说「N 个同名客户只对上了其中一个」。
- **值太长**（复核 F7，共库上 `name` VARCHAR(200)、`customer_no` VARCHAR(32)，宽度以 `db._MYSQL_COLUMN_TYPES`
  为准）：名字太长这一家跳过并说；别的格太长那一格当空、消息里点名——不截断，截断的编号就是另一个编号。

映射（只映射本机表真有的列，以 `bll/store/db._CUSTOMERS_TABLE_SQL` 为准）
----------------------------------------------------------------------------
name / short_name / tax_no / bank（服务器 `bank_info.bank`）/ bank_account / address /
contact + mobile（主联系人的姓名与电话；没标主联系人就不填）/ customer_no（`credit_note` 里
写着「ERP编号 X」才有）/ salesman（`owner_username`）。服务器上别的字段（客户类型、行业、
账期备注……）本机表没有对应列，不塞进备注（`note` 是人写的）。

`SOURCE_ZH`（`bll/store/customers.py`）里 `brain` 翻成「明言大脑」；不翻的话客户资料对话框
会把英文码摆给人看（铁律 6）。
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from bll import clock
from bll.brain.errors import BrainError
from bll.brain.models import Customer

#: 同步建出来的行的 `source` 值
SOURCE = "brain"

#: 服务器「账期备注」里写着的 ERP 客户编号：「ERP编号 01862」「ERP 编号：01862」都认
_ERP_NO_RE = re.compile(r"ERP\s*编号\s*[:：]?\s*([0-9A-Za-z\-]+)")

#: 映射到本机表的列（除 name 之外）；顺序就是写库的顺序
_COLUMNS = ("short_name", "tax_no", "bank", "bank_account", "address", "contact", "mobile",
            "customer_no", "salesman")

#: 翻页最多翻多少页（服务器一直回同一页时不许转到天亮；正常一页几十家，客户上万家也够）
_MAX_PAGES = 2000

#: 取消（翻页阶段）时消息里那一句
CANCELLED_BEFORE_WRITE = "中途停下了：还没开始写本机表，一个都没写。"


def _log(msg: str) -> None:
    print(f"[brain.sync_customers] {msg}", file=sys.stderr, flush=True)


def norm_name(name: Any) -> str:
    """客户名归一：去首尾空白、内部连续空白（含全角空格）收成一个（与 `store.customers.create_customer` 同口径）。"""
    return " ".join(str(name or "").split())


def erp_no_from_note(note: Any) -> str:
    """从账期备注里抠 ERP 客户编号；没写就是空串。"""
    m = _ERP_NO_RE.search(str(note or ""))
    return m.group(1) if m else ""


def column_limits() -> Dict[str, int]:
    """共库上每一列的最大长度（`db._MYSQL_COLUMN_TYPES` 里 `customers.<列>` 的 VARCHAR 宽度）；
    没声明的列不限。SQLite 上本来不限，但同一份数据到了共库就会 1406——按共库的口径拦。"""
    try:
        from bll.store import db as _db

        types = getattr(_db, "_MYSQL_COLUMN_TYPES", {}) or {}
    except Exception:  # noqa: BLE001 - 读不到就不限
        return {}
    out: Dict[str, int] = {}
    for key, typ in types.items():
        if not str(key).startswith("customers."):
            continue
        m = re.search(r"VARCHAR\((\d+)\)", str(typ))
        if m:
            out[str(key).split(".", 1)[1]] = int(m.group(1))
    return out


def map_fields(customer: Customer) -> Dict[str, str]:
    """一位明言大脑客户 → 本机表的列（含 `name`）。没给的值是空串（由合并那一步决定动不动）。"""
    primary = customer.primary_contact
    out = {
        "name": norm_name(customer.name),
        "short_name": str(customer.short_name or ""),
        "tax_no": str(customer.tax_no or ""),
        "bank": str(customer.bank_name or ""),
        "bank_account": str(customer.bank_account or ""),
        "address": str(customer.address or ""),
        "contact": str(primary.name or "") if primary is not None else "",
        "mobile": str(primary.phone or "") if primary is not None else "",
        "customer_no": erp_no_from_note(customer.credit_note),
        "salesman": str(customer.owner_username or ""),
    }
    return {k: " ".join(v.split()) if k != "address" else v.strip() for k, v in out.items()}


@dataclass
class SyncResult:
    total: int = 0
    created: int = 0
    updated: int = 0
    kept_local: int = 0
    unchanged: int = 0
    #: 服务器上没名字的客户（本机表以名字为键，对不上，跳过）
    skipped: int = 0
    #: 名字太长（超过共库那一列的宽度）的客户，跳过
    too_long: int = 0
    #: 某一格太长当空处理的次数
    trimmed: int = 0
    #: 服务器上同名客户里没对上的那几个
    same_name: int = 0
    #: 名字对上了某一行、ERP 编号却属于本机另一行的家数（编号没写）
    no_conflicts: int = 0
    #: 中途被取消了（`written` 说明取消时已写进多少）
    cancelled: bool = False
    #: 取消时已经提交进本机的家数
    written: int = 0
    message: str = ""
    #: 太长被当空的那几格（客户名 → 列），最多记前几条，给日志与消息举例
    trimmed_examples: List[str] = field(default_factory=list)


def _summary(r: SyncResult) -> str:
    text = (f"明言大脑：共 {r.total} 个客户，新建档 {r.created}，补齐/更新 {r.updated}，"
            f"本机改过没动 {r.kept_local}，其余一致。")
    if r.skipped:
        text += f"另有 {r.skipped} 个没有名称，对不上本机表，跳过了。"
    if r.too_long:
        text += f"{r.too_long} 个客户名超过共库那一列的长度，跳过了。"
    if r.trimmed:
        ex = "、".join(r.trimmed_examples[:3])
        text += f"{r.trimmed} 格太长没写（{ex}）。"
    if r.same_name:
        text += f"服务器上有 {r.same_name} 个同名客户只对上了其中一个。"
    if r.no_conflicts:
        text += f"{r.no_conflicts} 家的 ERP 编号在本机属于另一档，编号没写。"
    if r.cancelled:
        if r.written:
            text = f"中途停下了：已经写进本机 {r.written} 个，后面的没同步。" + text
        else:
            text = CANCELLED_BEFORE_WRITE
    return text


def _profile_of(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        data = json.loads(row.get("profile_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _untouched_brain_row(row: Dict[str, Any], profile: Dict[str, Any]) -> bool:
    """这一行是同步建的、而且自那次同步起本机没人改过：`updated_at` 仍等于 `brain_synced_at`，
    **并且**映射的那几格还是上次同步写下的值（`profile_json.brain_fields`）。

    第二道是必须的：时间戳只到秒，同一秒里同步完、人又改了一格，两个时间戳一样，只看它就会把
    人刚改的那一格当成「没人改过」整行盖掉。误判成「改过」只是少更新几格（下次仍只补空），
    误判成「没改过」会覆盖人的值——两道都过才算没人改过。"""
    if str(row.get("source") or "") != SOURCE:
        return False
    synced = str(profile.get("brain_synced_at") or "")
    if not synced or str(row.get("updated_at") or "") != synced:
        return False
    last = profile.get("brain_fields")
    if not isinstance(last, dict):
        return False
    return all(str(row.get(col) or "") == str(last.get(col) or "") for col in _COLUMNS)


class _LocalIndex:
    """本机 `customers` 表一次读进来，按归一名 / 折叠名 / ERP 编号索引（复核 F1 / F2）。
    写库之后 `update` / `add` 把内存里那份跟着改，同一趟里后面的客户对得上刚写的行。"""

    def __init__(self, conn: Any) -> None:
        self.by_name: Dict[str, Dict[str, Any]] = {}
        self.by_fold: Dict[str, Dict[str, Any]] = {}
        self.by_no: Dict[str, Dict[str, Any]] = {}
        for raw in conn.execute("SELECT * FROM customers").fetchall():
            self.add(dict(raw))

    def add(self, row: Dict[str, Any]) -> None:
        name = norm_name(row.get("name"))
        if name:
            self.by_name.setdefault(name, row)
            self.by_fold.setdefault(name.casefold(), row)
        no = str(row.get("customer_no") or "").strip()
        if no:
            self.by_no.setdefault(no, row)

    def find(self, name: str, customer_no: str) -> Optional[Dict[str, Any]]:
        row = self.by_name.get(name)
        if row is None and customer_no:
            row = self.by_no.get(customer_no)
        if row is None:
            row = self.by_fold.get(name.casefold())
        return row

    def owner_of_no(self, customer_no: str) -> Optional[Dict[str, Any]]:
        return self.by_no.get(customer_no) if customer_no else None

    def update(self, row: Dict[str, Any], sets: Dict[str, Any]) -> None:
        row.update(sets)
        no = str(row.get("customer_no") or "").strip()
        if no:
            self.by_no.setdefault(no, row)


def _apply_one(conn: Any, index: _LocalIndex, customer: Customer, fields: Dict[str, str],
               stamp: str, result: SyncResult, limits: Dict[str, int]) -> None:
    name = fields["name"]
    # 太长的格：不截断（截断的编号就是另一个编号），当空并点名
    for col in _COLUMNS:
        cap = limits.get(col)
        if cap and len(fields[col]) > cap:
            fields[col] = ""
            result.trimmed += 1
            if len(result.trimmed_examples) < 3:
                result.trimmed_examples.append(f"{name} 的 {col}")
    row = index.find(name, fields["customer_no"])
    # ERP 编号属于本机另一行：编号不写（两行共一个编号，ERP 清单下次导入会挂到谁头上说不清）
    if fields["customer_no"]:
        owner = index.owner_of_no(fields["customer_no"])
        if owner is not None and (row is None or owner.get("id") != row.get("id")):
            fields["customer_no"] = ""
            result.no_conflicts += 1
    stamp_keys = {"brain_id": customer.id, "brain_updated_at": customer.updated_at or "",
                  "brain_synced_at": stamp,
                  # 这一次服务器给的那几格（`_untouched_brain_row` 靠它认「没人改过」）
                  "brain_fields": {c: fields[c] for c in _COLUMNS}}
    if row is None:
        cols = ["name", "aliases_json", "source", "profile_json", "updated_at", *_COLUMNS]
        vals = [name, "[]", SOURCE, json.dumps(stamp_keys, ensure_ascii=False), stamp,
                *[fields[c] for c in _COLUMNS]]
        conn.execute(f"INSERT INTO customers({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                     vals)
        new_id = conn.execute("SELECT id FROM customers WHERE name = ? ORDER BY id DESC",
                              (name,)).fetchone()
        index.add({"id": (dict(new_id)["id"] if new_id is not None else None), "name": name,
                   "source": SOURCE, "updated_at": stamp,
                   "profile_json": json.dumps(stamp_keys, ensure_ascii=False),
                   **{c: fields[c] for c in _COLUMNS}})
        result.created += 1
        return

    current = row
    profile = _profile_of(current)
    last_fields = profile.get("brain_fields") if isinstance(profile.get("brain_fields"), dict) else {}
    sets: Dict[str, str] = {}
    kept = 0
    untouched = _untouched_brain_row(current, profile)
    if untouched:
        # 整行跟服务器走（本机没人碰过，服务器改了什么这里就是什么，清空的也清空）
        for col in _COLUMNS:
            if str(current.get(col) or "") != fields[col]:
                sets[col] = fields[col]
    else:
        for col in _COLUMNS:
            local = str(current.get(col) or "").strip()
            if fields[col] and not local:
                if str(last_fields.get(col) or "") == fields[col]:
                    kept += 1                      # 上次同步写过同一个值、现在空着：人清掉的，不回填
                else:
                    sets[col] = fields[col]
            elif fields[col] and local and local != fields[col]:
                kept += 1
    same_stamp = (profile.get("brain_id") == customer.id
                  and str(profile.get("brain_updated_at") or "") == (customer.updated_at or ""))
    if not sets and same_stamp:
        if kept:
            result.kept_local += 1
        else:
            result.unchanged += 1
        return
    # 写：列的改动 + 来历。改了列的、或本来就是「没人改过的同步行」，`updated_at` 跟 `brain_synced_at`
    # 写同一时刻，下次才认得出「没人改过」；人改过的行只刷来历，不动它的 `updated_at`（那是人改的时刻）。
    # 已有行的 `source` 一律不动：不是同步建的就不能标成 brain（标了下次就会整行跟服务器走）
    changed_cols = bool(sets)
    profile.update(stamp_keys)
    sets["profile_json"] = json.dumps(profile, ensure_ascii=False)
    if changed_cols or untouched:
        sets["updated_at"] = stamp
    assign = ", ".join(f"{k} = ?" for k in sets)
    conn.execute(f"UPDATE customers SET {assign} WHERE id = ?",
                 [*sets.values(), int(current["id"])])
    index.update(current, sets)
    if changed_cols:
        result.updated += 1
    elif kept:
        result.kept_local += 1
    else:
        result.unchanged += 1


def _fetch_all(client: Any, limit: int, cancel: Optional[Callable[[], bool]],
               result: SyncResult) -> Tuple[List[Customer], Optional[int]]:
    """把服务器上的客户整份翻回来（不碰库）。取消 → `result.cancelled`，返回已翻到的（调用方不写）；
    服务器出错原样抛 `BrainError`。"""
    customers: List[Customer] = []
    offset = 0
    total_hint: Optional[int] = None
    for _page_no in range(_MAX_PAGES):
        if cancel is not None and cancel():
            result.cancelled = True
            return customers, total_hint
        page = client.list_customers(limit=limit, offset=offset)
        items: List[Customer] = list(getattr(page, "items", None) or [])
        if getattr(page, "total", None) is not None:
            total_hint = int(page.total)
        customers.extend(items)
        offset += len(items)
        if not items or len(items) < limit or (total_hint is not None and offset >= total_hint):
            return customers, total_hint
    _log(f"翻了 {_MAX_PAGES} 页还没到头（offset={offset}），停下；已翻到的照常写")
    return customers, total_hint


def _group_by_name(customers: List[Customer], index: _LocalIndex,
                   result: SyncResult) -> List[Tuple[Customer, Dict[str, str]]]:
    """按归一名分组，一组只留一个：优先本机那一行上次记下的 `brain_id`，没记过取先出现的。"""
    groups: Dict[str, List[Tuple[Customer, Dict[str, str]]]] = {}
    order: List[str] = []
    for customer in customers:
        fields = map_fields(customer)
        if not fields["name"]:
            result.skipped += 1
            continue
        if fields["name"] not in groups:
            groups[fields["name"]] = []
            order.append(fields["name"])
        groups[fields["name"]].append((customer, fields))
    chosen: List[Tuple[Customer, Dict[str, str]]] = []
    for name in order:
        group = groups[name]
        pick = group[0]
        if len(group) > 1:
            ids = {c.id for c, _f in group}
            if len(ids) > 1:
                result.same_name += len(ids) - 1
            row = index.find(name, "")
            wanted = _profile_of(row).get("brain_id") if row is not None else None
            for cand in group:
                if wanted is not None and cand[0].id == wanted:
                    pick = cand
                    break
        chosen.append(pick)
    return chosen


def sync_into_local(conn: Any, client: Any, *, progress: Optional[Callable[[int, int], None]] = None,
                    cancel: Optional[Callable[[], bool]] = None,
                    page_size: Optional[int] = None) -> SyncResult:
    """把 `client.list_customers` 翻出来的客户全部并进本机 `customers` 表。口径见文件头。

    `conn` 是本机库的连接（调用方开、调用方关，线程里用就在线程里开）；`client` 是 `BrainClient`
    （或同形状的假的）；`progress(done, total)` 每写完一批报一次（total = 要写的家数）；
    `cancel()` 翻页之间、写库每批之间各问一次：翻页时停 = 一个都没写，写库时停 = 已提交的留着。
    服务器取不到抛 `BrainError`（那时还没写库）。
    """
    result = SyncResult()
    limit = int(page_size or getattr(getattr(client, "settings", None), "customer_page_size", 0) or 50)
    customers, _total_hint = _fetch_all(client, limit, cancel, result)
    if result.cancelled:
        result.message = _summary(result)
        return result
    index = _LocalIndex(conn)
    limits = column_limits()
    name_cap = limits.get("name")
    chosen = _group_by_name(customers, index, result)
    if name_cap:
        keep = []
        for customer, fields in chosen:
            if len(fields["name"]) > name_cap:
                result.too_long += 1
                _log(f"客户名超过 {name_cap} 字，跳过：{fields['name'][:40]}…")
                continue
            keep.append((customer, fields))
        chosen = keep
    result.total = len(chosen)
    stamp = clock.now_str()
    done = 0
    for start in range(0, len(chosen), max(1, limit)):
        if cancel is not None and cancel():
            result.cancelled = True
            break
        for customer, fields in chosen[start:start + max(1, limit)]:
            _apply_one(conn, index, customer, fields, stamp, result, limits)
            done += 1
        conn.commit()                              # 一批一提交：锁只在写这几毫秒里
        result.written = done
        if progress is not None:
            progress(done, len(chosen))
    if result.cancelled:
        result.total = done
    result.message = _summary(result)
    return result
