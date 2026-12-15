"""订单号与归属：新建一单、填 / 改订单号、把文件 / 任务单 / 沟通记录归到某一单名下。

定位
----
**2026-10-23 起一单只有一个号：订单号**（用户「把现有结构里的合同号和任务单号都弃用，只用订单号，也就是 JX 开头的
ERP 系统里的唯一号」）。订单号 = `orders.order_no`，ERP（LKD）出的 JX 号，形态在 config/app.yaml 的
`order_no.external_pattern`（缺省 `^JX\\d{9}$`，铁律 4）。所有单据靠 `order_id` 连接：files / task_sheets /
material_lists / contracts / chat_messages 的 order_id。

拍板（2026-10-23，问过用户）
--------------------------
- **没有 JX 号的单空着**，界面写「未提供」；**不再出 LS 临时号**（原先 `generate_order_no` / `assign_order_no` /
  `assign_missing_order_nos` 那一套删了）。号到了由人填（`set_order_no`），或导入带这个号的生产任务单时自动填上。
- **纸面合同上的合同号彻底不读**：导入合同不再按它找单 / 建单（原先的口径 5 作废），解析器也不读它。
- **任务单号不当号用**：任务单号 `JX…​.分单序` 去掉 `.n` 就是订单号，导入时按它挂单 / 建单（`adopt_order`），
  界面与检索只认订单号。
- **单据号（S 打头）弃用**：不再能填、不再能按它找单（`set_doc_no` / `normalize_doc_no` 删了）。
- 老列 `contract_no` / `external_order_no` / `doc_no` 留在库里给还没升级的客户端，新代码**不拿它当号用**。
  **过渡期的两个例外**（2026-10-23 发版前放行审：还没升级的 1.5.0 电脑导入生产任务单只把 JX 号写进
  `contract_no`，新版按 `order_no` 找不到就另立一单，文件夹重复，事后补跑迁移也救不回来——号已经被新的那单占了）：
  ① **认领**：`find_order` 按 `order_no` 找不到时，再认 `order_no` 还空着、而 `contract_no` / `external_order_no`
  恰好是这个 JX 号的那一单（`_legacy_holder`）；导入任务单、填号碰到它就把号填给它（`adopt_order` / `fill_order_no`），
  不另立。只认 JX 形态，LS 号、纸面合同号、S 单据号照旧不认。
  ② **镜像**：新版填上 / 改 / 清订单号时，`contract_no` 是空的、是 LS 临时号、或正是旧号的，跟着写成同一个号
  （`_mirror_contract_no`）——还没升级的电脑按 `contract_no` 认单，看得见新版建的单、导同一张任务单不再另立。
  别的单已经占着这个号、或那一格写着纸面合同号 / S 单据号的不动。等每一台都升上来，这两条就只剩历史意义。
- **JX 号只核形态、不再要求库里先有**（原先 `external_order_exists` 要求本库里先有带这个号的任务单）：
  若依弃用之后没处可查，而订单号从此要人照 ERP 里看到的填。一号一单由库层唯一索引 `idx_orders_orderno_uniq` 兜住。
- **一个文件夹几个 JX 号**（2026-12-07 第 2 条，拍板「一个文件夹记几个 JX 号：第一个当订单号，其余挂在这个文件夹上，按任何一个号
  都搜得到」）：一份合同分几单录进 ERP 时，第一单的号照旧写 `orders.order_no`，其余的记在 `form_drafts`（`form_key = "order-jx:<号>"`，
  零 DDL，`add_order_no`；一个号只许在一单上，查重同 `find_order`）。`find_order` / `find_visible_order` 也认它们（车间、导入、明言AI 都经它），
  检索栏「订单号」按任何一个都找得到（`order_filter.resolve_filters`），订单概况列全（`extra_order_nos`）。
  **2026-12-12 起人也能写几个**（用户：「一个订单文件夹可以对应几个 ERP 的订单号」「哪一个都能删，哪一个当订单号由人挑（第一个）」）：
  整组换走 `set_order_numbers`（编辑订单号那一窗、网页版、明言AI），判形态与重复走 `numbers_problem`（不连库），
  一单的全部号 `order_numbers` / `numbers_of`。存法不变（老版本照旧只认 `orders.order_no`）：一个号不在两处——填成订单号的那个号
  另记的那一行跟着拿掉（`set_order_no` / `fill_order_no` / `set_order_numbers`）；清掉订单号而还另记着号时第一个改作订单号。

其余
----
- create_order 顺手给客户建档（upsert_customer），保证客户名册里有它。
- 归属操作只改 order_id 一列，不动任何内容；取消归属 = order_id 置空。
- 本模块**没有删除**：删除集中在 bll/store/deletes.py。
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata

from bll import clock
from bll.config import load_app_config

_DEFAULT_PATTERN = r"^JX\d{9}$"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: 任务单号的分单序（`JX260801004.1` 的 `.1`）：去掉它就是订单号
_SPLIT_RE = re.compile(r"\.\d+$")

#: 没有订单号时界面上写的（铁律 3：缺值如实说）
NO_ORDER_NO = "未提供"

#: 归属对象 → (表名, 中文)
_BIND_TABLES = {
    "file": ("files", "文件"),
    "chat_message": ("chat_messages", "沟通记录"),
}


# ---------------------------------------------------------------- 订单号的形态

def _company_value(key: str) -> str:
    """本厂资料（company.yaml，按公司下发）里的一格；读不出 / 占位 → 空串。"""
    try:
        from bll import company

        return company.value_of(key)
    except Exception:  # noqa: BLE001 - 本厂资料坏了不该拦住接单，回落 app.yaml
        return ""


def order_no_pattern() -> re.Pattern:
    """订单号的形态：先看本厂资料（company.yaml 的 `order_no_pattern`，按公司下发——2026-11-16 明之言有自己的前缀，
    不能每台电脑手改 app.yaml），再看本机 config/app.yaml 的 `order_no.external_pattern`；都没有或写坏回落 `^JX\\d{9}$`。"""
    for text in (_company_value("order_no_pattern"), _app_pattern()):
        if not text:
            continue
        try:
            return re.compile(text)
        except re.error:
            continue
    return re.compile(_DEFAULT_PATTERN)


def _app_pattern() -> str:
    try:
        raw = load_app_config().get("order_no")
    except Exception:  # noqa: BLE001 - 配置坏了不该拦住接单
        raw = None
    return str(raw.get("external_pattern") or "") if isinstance(raw, dict) else ""


def normalize_order_no(text) -> str:
    """去掉所有空白（含全角）、全角字母数字折成半角、整串大写；像 `JX260801004.1` 这样带分单序的，
    去掉 `.n` 之后是订单号形态就只留订单号。别的样子原样（折过）交回，交给 `is_order_no` 去判。"""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = re.sub(r"\s+", "", t).upper()
    base = _SPLIT_RE.sub("", t)
    if base != t and order_no_pattern().match(base):
        return base
    return t


def is_order_no(text) -> bool:
    """这个号是不是订单号的形态（折过之后）。"""
    no = normalize_order_no(text)
    return bool(no) and order_no_pattern().match(no) is not None


def order_no_problem(text) -> str:
    """填进来的订单号哪儿不对：空串 = 能用。只核形态（见文件头：不再要求库里先有）。"""
    no = normalize_order_no(text)
    if not no:
        return "订单号是空的。"
    pattern = order_no_pattern()
    if not pattern.match(no):
        shown = str(text or "").strip()
        if pattern.pattern == _DEFAULT_PATTERN:
            return f"「{shown}」不是订单号的形态（要像 JX260801004 这样：JX 后面 9 位数字）。"
        # 改了形态（别家公司自己的前缀）：不拿缺省那家的号举例，举例用本厂资料的 order_no_example，没写就不举
        # （与手机销售仓 `erpf_text.order_no_problem` 逐字一样）
        sample = _company_value("order_no_example")
        return f"「{shown}」不是订单号的形态（要像 {sample} 这样）。" if sample else f"「{shown}」不是订单号的形态。"
    return ""


def order_no_text(order: dict | None) -> str:
    """一单的订单号，给人看：没有就写「未提供」。"""
    return str((order or {}).get("order_no") or "").strip() or NO_ORDER_NO


def order_said(order: dict | None) -> str:
    """说到这一单时的叫法：有号「订单号「JX…」」；没号用客户与项目认（「客户 · 项目」这一单（订单号未提供））。"""
    order = order or {}
    no = str(order.get("order_no") or "").strip()
    if no:
        return f"订单号「{no}」"
    who = " · ".join(x for x in (str(order.get("customer") or "").strip(),
                                 str(order.get("project_name") or "").strip()) if x)
    return f"「{who}」这一单（订单号{NO_ORDER_NO}）" if who else f"这一单（订单号{NO_ORDER_NO}）"


def order_no_of(conn: sqlite3.Connection, order_id) -> str:
    """一单的订单号；没有这一单或没号回空串（调用方显示「未提供」）。"""
    if order_id is None:
        return ""
    row = conn.execute("SELECT order_no FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    return str((row["order_no"] if row is not None else "") or "")


def order_no_of_files(conn: sqlite3.Connection, ids) -> str:
    """这几份文件挂着的那一单的订单号：每一份都是库里的文件、都挂在同一单、那一单有订单号才给，别的情况空串。

    合同上「合同号」那一格印的就是它（整理页、明言AI 的 `convert_file` 两条路同一份判据，2026-10-23 放行审）：
    框里有一份是从电脑上拖进来的（没有库编号）、或几份挂在不同的单上，就空着——原先整理页照资源页开着的那一单印号，
    别家客户的下单资料转出来的合同上印的是这一家的 JX 号。"""
    clean = list(ids or ())
    if conn is None or not clean or any(i is None for i in clean):
        return ""
    oids = set()
    for fid in clean:
        try:
            owners = _orders_of_file(conn, int(fid))
        except (TypeError, ValueError):
            return ""
        if len(owners) != 1:
            return ""                # 哪一单都不挂、或经任务单挂进了几单（ERP 导出的多单任务单）：认不出
        oids |= owners
    if len(oids) != 1:
        return ""
    return order_no_of(conn, next(iter(oids)))


def _orders_of_file(conn: sqlite3.Connection, fid: int) -> set:
    """一份文件挂在哪几单名下：`files.order_id`，再加上它解析出的任务单 / 料单 / 合同挂着的那几单
    （文件夹里按这几路一起列，`customer_overview.order_file_rows`；只经任务单挂进一单的文件也是那一单的，2026-10-23 放行审复核）。"""
    out = set()
    row = conn.execute("SELECT order_id FROM files WHERE id = ?", (fid,)).fetchone()
    if row is not None and row["order_id"] is not None:
        out.add(int(row["order_id"]))
    for sql in ("SELECT DISTINCT order_id FROM task_sheets WHERE file_id = ? AND order_id IS NOT NULL",
                "SELECT DISTINCT order_id FROM material_lists WHERE file_id = ? AND order_id IS NOT NULL",
                "SELECT DISTINCT order_id FROM contracts WHERE (file_id = ? OR scan_file_id = ?) AND order_id IS NOT NULL"):
        params = (fid, fid) if sql.count("?") == 2 else (fid,)
        out |= {int(r["order_id"]) for r in conn.execute(sql, params)}
    return out


def order_said_of(conn: sqlite3.Connection, order_id) -> str:
    """按 id 取 `order_said`；这一单不在了说「这一单」。"""
    if order_id is None:
        return "这一单"
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    return order_said(dict(row)) if row is not None else "这一单"


# ---------------------------------------------------------------- 新建 / 查询

#: 一个文件夹多出来的几个 JX 号在 `form_drafts` 里的键（见文件头「一个文件夹几个 JX 号」）
EXTRA_NO_PREFIX = "order-jx:"


def find_order(conn: sqlite3.Connection, order_no: str) -> dict | None:
    """按订单号精确找一单（折过再比）。不看账号的查看限制——查重用它。

    `order_no` 上没有这个号时，再认这个文件夹多记的几个号（`add_order_no`），再认过渡期老客户端写在老列里的那一单
    （`_legacy_holder`，见文件头「过渡期的两个例外」）：交回的那一行 `order_no` 还是空的，要不要把号填给它由调用方定
    （`adopt_order` / `fill_order_no` 会填）。"""
    no = normalize_order_no(order_no)
    if not no:
        return None
    row = conn.execute("SELECT * FROM orders WHERE order_no = ? ORDER BY id LIMIT 1", (no,)).fetchone()
    if row is not None:
        return dict(row)
    extra = _extra_holder(conn, no)
    if extra is not None:
        return extra
    return _legacy_holder(conn, no) if is_order_no(no) else None


def _extra_holder(conn: sqlite3.Connection, no: str) -> dict | None:
    """记着这个号（多记的那几个）的那一单；没有回 None。"""
    hit = conn.execute("SELECT order_id FROM form_drafts WHERE form_key = ? AND order_id IS NOT NULL"
                       " ORDER BY id LIMIT 1", (EXTRA_NO_PREFIX + no,)).fetchone()
    if hit is None:
        return None
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (int(hit["order_id"]),)).fetchone()
    return dict(row) if row is not None else None


def extra_order_nos(conn: sqlite3.Connection, order_id) -> list[str]:
    """这个文件夹多记的几个 JX 号（不含 `orders.order_no` 那一个），记的先后。"""
    if order_id is None:
        return []
    rows = conn.execute("SELECT form_key FROM form_drafts WHERE order_id = ? AND SUBSTR(form_key, 1, 9) = ?"
                        " ORDER BY id", (int(order_id), EXTRA_NO_PREFIX)).fetchall()
    return [str(r["form_key"])[len(EXTRA_NO_PREFIX):] for r in rows]


def extra_nos_by_order(conn: sqlite3.Connection, ids) -> dict:
    """几单各自多记的 JX 号：{订单 id: [号…]}（列文件夹时一次带上，一条 IN 查询一块 900 个，Win7 那套 SQLite 上限 999）。"""
    wanted = sorted({int(i) for i in ids or [] if i is not None})
    out: dict = {}
    for at in range(0, len(wanted), 900):
        chunk = wanted[at:at + 900]
        rows = conn.execute(
            f"SELECT order_id, form_key FROM form_drafts WHERE order_id IN ({','.join('?' * len(chunk))})"
            " AND SUBSTR(form_key, 1, 9) = ? ORDER BY id", (*chunk, EXTRA_NO_PREFIX)).fetchall()
        for r in rows:
            out.setdefault(int(r["order_id"]), []).append(str(r["form_key"])[len(EXTRA_NO_PREFIX):])
    return out


def numbers_of(order: dict | None) -> list[str]:
    """一单记着的全部订单号（2026-12-12）：第一个是订单号（`orders.order_no`），后面是这个文件夹另记的（`order_nos_extra`，
    `customer_overview._orders` 带上的那一格）。去掉空的、重复的。纯函数，不连库。"""
    order = order or {}
    out: list[str] = []
    for no in [order.get("order_no"), *(order.get("order_nos_extra") or [])]:
        text = str(no or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def order_numbers(conn: sqlite3.Connection, order_id) -> list[str]:
    """一单记着的全部订单号：第一个是订单号，后面是这个文件夹另记的（记的先后）。没有这一单、没有号回 []。"""
    if order_id is None:
        return []
    return numbers_of({"order_no": order_no_of(conn, order_id),
                       "order_nos_extra": extra_order_nos(conn, order_id)})


def _as_list(raw) -> list:
    """「几个号」那一格：一个字串当一个号（明言AI 偶尔只交一个字串），别的照列表收；None 是空表。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    return list(raw)


def numbers_problem(raw) -> str:
    """一组订单号（第一个当订单号）哪儿不对：空串 = 能用。不连库（编辑订单号那一窗、网页版、明言AI 卡片之前都先问它）。
    空着的那几格不算（编辑窗里多出来的空行）；每一个只核形态（`order_no_problem`）；折过之后一样的两个算写了两遍。
    一个号是不是在别的单上要连库查，交给 `set_order_numbers`。"""
    seen: list[str] = []
    for text in _as_list(raw):
        shown = str(text or "").strip()
        if not shown:
            continue
        problem = order_no_problem(shown)
        if problem:
            return problem
        no = normalize_order_no(shown)
        if no in seen:
            return f"「{no}」写了两遍。"
        seen.append(no)
    return ""


def _clean_numbers(raw) -> list[str]:
    """一组订单号折过、去掉空的（先过 `numbers_problem`，这里不再判形态与重复）。"""
    out: list[str] = []
    for text in _as_list(raw):
        no = normalize_order_no(str(text or "").strip()) if str(text or "").strip() else ""
        if no and no not in out:
            out.append(no)
    return out


def _nos_said(nos) -> str:
    return "、".join(nos)


def numbers_changed_said(now) -> str:
    """编辑订单号那一窗打开之后这一单的号被别处改过（ERP 录入刚另记了一个、别的电脑改过）：不改的那一句（只说原因，铁律 12）。"""
    nos = [str(n or "").strip() for n in now or [] if str(n or "").strip()]
    shown = f"现在是「{_nos_said(nos)}」" if nos else "现在没有订单号"
    return f"这一单的订单号刚被改过，{shown}，没有改。"


def _with_note(why: str, note: str) -> str:
    """变更日志那一格：程序自己的说明（「原先另记的号改作订单号」）接上调用方给的来历（`note`）。"""
    return "；".join(x for x in (str(why or "").strip(), str(note or "").strip()) if x)


def set_order_numbers(conn: sqlite3.Connection, order_id: int, numbers, *, expected=None, note: str = "") -> str:
    """把一单记着的订单号整组换成 `numbers`（2026-12-12 用户：「一个订单文件夹可以对应几个 ERP 的订单号，『订单号』那一格能写几个，
    哪一个都能删，哪一个当订单号由人挑（第一个）」）。第一个写 `orders.order_no`，其余记在这个文件夹上（`order-jx:<号>`），
    空表 = 都清掉。返回中文结果；不合规抛 ValueError（中文），一个字都不改。

    - 每一个号先查重（同 `find_order`：别的单的订单号、别的单另记的、过渡期老列里写着的）：有一个在别的单上就整组不改；
    - **只有一个号、前后都没有另记的**照旧走 `set_order_no`（结果那一句与原先一字不差）；
    - 别的在一个事务里改：清掉这一单另记的那几行、换订单号（撞库层唯一索引照 `set_order_no` 说）、照给的先后重记另记的，
      不中途提交（`save_draft` 会提交，这里不用它）；
    - 变更日志：订单号换了记一笔 `set_order_no`（「订单号」那一格从几改成几），这个文件夹新记上的号、拿掉的号各记一笔。
    - `expected`：编辑那一窗打开时这一单记着的那几个号（2026-12-12 复核）。给了而库里现在的不一样（窗开着时 ERP 录入另记了一个、
      别的电脑改过）就不改、抛 `numbers_changed_said`——整组换会把人没见过的那几个号悄悄拿掉。
    - `note`：这一回为什么改（变更日志那几笔接在后面，2026-12-13：ERP 里删掉的单、号跟着拿掉时写「ERP 里这张单已经删了」）。
    """
    problem = numbers_problem(numbers)
    if problem:
        raise ValueError(problem)
    wanted = _clean_numbers(numbers)
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的订单。")
    old = str(row["order_no"] or "")
    old_extras = extra_order_nos(conn, order_id)
    if expected is not None:
        now = numbers_of({"order_no": old, "order_nos_extra": old_extras})
        if [normalize_order_no(n) for n in now] != _clean_numbers(expected):
            raise ValueError(numbers_changed_said(now))
    new = wanted[0] if wanted else ""
    new_extras = wanted[1:]
    if not old_extras and not new_extras:
        return set_order_no(conn, order_id, new, note=note)
    old_all = numbers_of({"order_no": old, "order_nos_extra": old_extras})
    if old == new and old_extras == new_extras:
        tail = f"，另记「{_nos_said(new_extras)}」" if new_extras else ""
        return f"订单号还是「{old or NO_ORDER_NO}」{tail}，没有改动。"
    for no in wanted:
        dup = find_order(conn, no)
        if dup is not None and int(dup["id"]) != int(order_id):
            raise ValueError(f"订单号「{no}」已经在另一单上了{_holder_note(dup)}，一个号只能对一单。")
    from bll.store import changelog, dbapi

    oid = int(order_id)
    try:
        _forget_extra_rows(conn, oid)
        if new != old:
            conn.execute("UPDATE orders SET order_no = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
                         (new, oid))
        for no in new_extras:
            conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                         (EXTRA_NO_PREFIX + no, oid, no, json.dumps({"order_no": no}, ensure_ascii=False)))
    except dbapi.IntegrityError as exc:
        # 库层唯一索引兜住并发撞号（另一台机器刚把同一个号填到别的单上）；说人话（铁律 6）
        conn.rollback()
        raise ValueError(f"订单号「{new}」刚被别人用掉了，一个号只能对一单。") from exc
    if new != old:
        _mirror_contract_no(conn, oid, new, old)
        why = ""
        if old and old in new_extras:
            why = "原来的订单号另记在这个文件夹上"
        elif new and new in old_extras:
            why = "原先另记的号改作订单号"
        changelog.record(conn, action="set_order_no", entity_kind="order", entity_id=oid, order_id=oid,
                         field="订单号", old=old, new=new, note=_with_note(why, note), commit=False)
    for no in new_extras:
        if no not in old_all:
            changelog.record(conn, action="set_order_no", entity_kind="order", entity_id=oid, order_id=oid,
                             field="订单号", old="", new=no, note=_with_note("这个文件夹另记的号", note), commit=False)
    for no in old_all:
        if no not in wanted and no != old:
            changelog.record(conn, action="set_order_no", entity_kind="order", entity_id=oid, order_id=oid,
                             field="订单号", old=no, new="", note=_with_note("拿掉这个文件夹另记的号", note), commit=False)
    conn.commit()
    if any(no not in old_all for no in wanted):
        # 回路账：人给这个文件夹添了原先没有的号，当场记一笔（2026-12-15，`bll/loop_detours`）
        from bll import loop_detours

        loop_detours.number_by_hand(conn, oid, loop_detours.VIA_FILL)
    moved = _move_archive_dir(conn, oid, str(row["customer"] or ""), str(row["project_name"] or ""),
                              old, new) if old and new and old != new else ""
    if not new:
        return f"订单号「{_nos_said(old_all)}」已清掉，这一单现在没有订单号，名下的资料一条都没动。"
    dropped = [n for n in old_extras if n not in wanted]
    tail = f"，另记「{_nos_said(new_extras)}」" if new_extras else ("，另记的号已清掉" if dropped else "")
    if new == old:
        head = f"订单号还是「{new}」"
    elif not old:
        head = f"订单号已填上「{new}」"
    else:
        head = f"订单号已从「{old}」改成「{new}」"
    return f"{head}{tail}，名下的资料一条都没动{moved}。"


def add_order_no(conn: sqlite3.Connection, order_id: int, no: str, *, note: str = "") -> str:
    """给这个文件夹多记一个 JX 号（一份合同分几单录进 ERP，第二单起的号）。提交。返回记上的号；形态不对、已经在别的单上了
    回空串（调用方照实说）；已经是这一单的号回那个号。这一单还没有订单号时照 `fill_order_no` 填订单号。改动进变更日志。"""
    from bll.forms import save_draft
    from bll.store import changelog

    no = normalize_order_no(no)
    if not is_order_no(no):
        return ""
    hit = find_order(conn, no)
    if hit is not None:
        return no if int(hit["id"]) == int(order_id) else ""
    if not order_no_of(conn, order_id):
        got = fill_order_no(conn, order_id, no, note=note)
        conn.commit()
        return got
    changelog.record(conn, action="set_order_no", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="订单号", old="", new=no,
                     note=note or "一份合同分几单录进 ERP，这个文件夹多记的号", commit=False)
    save_draft(conn, EXTRA_NO_PREFIX + no, {"order_no": no}, order_id=int(order_id), title=no)   # 连同变更日志一起提交
    return no


def _legacy_holder(conn: sqlite3.Connection, no: str) -> dict | None:
    """`order_no` 还空着、老列里却写着这个 JX 号的那一单：老合同号那一格优先，其次记过的 ERP 号。

    与迁移（`order_no_move`）同一个认法：折过再比——1.5.0 手填允许小写、带分单序（`jx260801201`、`JX260801202.1`），
    逐字比认不出就又另立一单（2026-10-23 放行审复核）。"""
    for col in ("contract_no", "external_order_no"):
        rows = conn.execute(
            f"SELECT * FROM orders WHERE order_no = '' AND (UPPER(TRIM({col})) = ? OR UPPER(TRIM({col})) LIKE ?)"
            " ORDER BY id", (no, no + ".%")).fetchall()
        for row in rows:
            if normalize_order_no(row[col]) == no:
                return dict(row)
    return None


def _holder_note(order: dict | None) -> str:
    """查重撞上的那一单，括号里用客户与项目认（号就是撞上的那一个，再说一遍没用，2026-10-23 放行审）；认不出就不加。"""
    order = order or {}
    who = " · ".join(x for x in (str(order.get("customer") or "").strip(),
                                 str(order.get("project_name") or "").strip()) if x)
    return f"（「{who}」那一单）" if who else ""


def _mirror_contract_no(conn: sqlite3.Connection, order_id: int, new_no: str, old_no: str = "") -> None:
    """过渡期把订单号也写进老的 `contract_no`，让还没升级的客户端认得出这一单（见文件头「过渡期的两个例外」②）。

    只在那一格是空的、是 LS 临时号、或正是旧号时写；别的单已经占着这个号的不写（老库那一列有唯一索引）。
    清号时那一格正是旧号的跟着清。写不成不拦订单号那一下（这一格只是给老客户端看的），不提交。"""
    try:
        row = conn.execute("SELECT contract_no FROM orders WHERE id = ?", (int(order_id),)).fetchone()
        if row is None:
            return
        cur = str(row["contract_no"] or "").strip()
        if old_no and old_no != new_no:
            # 旧号从老的 ERP 号一格里也拿掉（2026-10-23 放行审复核）：1.5.0 采用的单两格都写着号，只清合同号那一格的话，
            # 这一单又成了「号写在老列里、订单号空着」的样子——`_legacy_holder` 认它，人清掉的号挪不到别的单上，
            # 再导一次任务单还被认领回来
            conn.execute("UPDATE orders SET external_order_no = '' WHERE id = ? AND external_order_no = ?",
                         (int(order_id), old_no))
        if not new_no:
            if old_no and cur == old_no:
                conn.execute("UPDATE orders SET contract_no = '' WHERE id = ?", (int(order_id),))
            return
        if cur == new_no:
            return
        if cur and not cur.upper().startswith("LS") and cur != old_no:
            return                       # 纸面合同号 / S 单据号：老客户端靠它认合同，不动
        taken = conn.execute("SELECT id FROM orders WHERE contract_no = ? AND id <> ? LIMIT 1",
                             (new_no, int(order_id))).fetchone()
        if taken is not None:
            return
        conn.execute("UPDATE orders SET contract_no = ? WHERE id = ?", (new_no, int(order_id)))
    except Exception:  # noqa: BLE001 - 老客户端看的那一格写不成，不拦新版的订单号
        import logging

        logging.getLogger(__name__).warning("订单号没能同步到老的合同号一格（单 %s）", order_id, exc_info=True)


def find_visible_order(conn: sqlite3.Connection, text: str) -> dict | None:
    """按订单号找一单，这个账号看不见的那一单当找不到（只看标过「信息收集完全」的文件夹的账号，2026-10-20，bll/auth/limits.py）。
    找不到时那句话由 `missing_order_said` 说（说的是「不在你能看的范围里」，不说「库里没有」）。"""
    hit = find_order(conn, text)
    from bll.auth import limits

    if hit is not None and not limits.can_see(conn, hit):
        return None
    return hit


def missing_order_said(conn: sqlite3.Connection, text: str, tail: str = "") -> str:
    """`find_visible_order` 找不到时说的那句：真没有就说没有；有、但这个账号看不见就照实说不在范围里。"""
    text = (text or "").strip()
    from bll.auth import limits

    hit = find_order(conn, text) if limits.filtering() else None
    if hit is not None:
        return f"订单号「{text}」那一单{limits.hidden_tail_for(conn, hit.get('id'))}{tail}"
    return f"没有找到订单号「{text}」{tail}"


def create_order(conn: sqlite3.Connection, *, customer: str, project_name: str = "",
                 order_date: str = "", delivery_date: str = "",
                 order_no: str = "", private: bool = False) -> tuple[int, str]:
    """新建一单。`order_no` 可以不给（ERP 里还没开单）：空着，界面写「未提供」。返回 (order_id, 订单号)。
    `private`（2026-12-08，`order_private.py`）：建成「不公开」，只有自己看得见；没登录公司账号抛 ValueError，一单都不建。

    参数不合规抛 ValueError（中文原因）；同号已存在也抛，绝不静默复用。
    只看标过「信息收集完全」的文件夹的账号不能新建（2026-10-20，`bll/auth/limits.py`：新单是草稿，他自己看不见）——
    闸门在这一处，资源页、首页、眼睛小窗、AI 的 `create_order` 都走它。
    """
    from bll.auth import limits

    limits.ensure_can_write()          # 外协人员动不了（2026-11-02）
    if limits.confirmed_only():
        raise ValueError(limits.NEW_FOLDER_SAID + "。")
    from bll.store import order_private

    me = limits.username_of() if private else ""
    if private and not (limits.private_applies() and order_private.valid_user(me)):
        raise ValueError(order_private.NOT_LOGGED_IN_SAID + "。")
    customer = (customer or "").strip()
    if not customer:
        raise ValueError("客户名不能为空：一单要归到某个客户名下。")
    raw_no = (order_no or "").strip()
    order_no = normalize_order_no(raw_no) if raw_no else ""
    if order_no:
        problem = order_no_problem(raw_no)
        if problem:
            raise ValueError(problem)
        dup = find_order(conn, order_no)
        if dup is not None:
            raise ValueError(f"订单号「{order_no}」已经有一单了{_holder_note(dup)}，一个号只能对一单。")
    order_date = (order_date or "").strip() or clock.today_str()
    delivery_date = (delivery_date or "").strip()
    for label, value in (("下单日期", order_date), ("交货日期", delivery_date)):
        if value and not _DATE_RE.match(value):
            raise ValueError(f"{label}不是 YYYY-MM-DD 格式。")

    try:
        from bll.sources.store import upsert_customer

        upsert_customer(conn, customer)
    except Exception:  # noqa: BLE001 - 建档失败不该拦住接单
        pass
    from bll.store import dbapi

    try:
        cur = conn.execute(
            "INSERT INTO orders(order_no, customer, customer_raw, project_name, status,"
            " order_date, delivery_date) VALUES(?,?,?,?,'collecting',?,?)",
            (order_no, customer, customer, (project_name or "").strip(),
             order_date, delivery_date))
    except dbapi.IntegrityError as exc:
        # 订单号库层唯一。上面的 find_order 查过一遍了，还能撞上只有一种情况：另一台机器在这两句之间
        # 把同一个号占了。把库的异常翻成中文人话（铁律 6），界面那层只接 ValueError
        conn.rollback()
        raise ValueError(f"订单号「{order_no}」刚被别人用掉了，一个号只能对一单。") from exc
    oid = int(cur.lastrowid)
    if order_no:
        _mirror_contract_no(conn, oid, order_no)
    from bll.store import changelog

    # 没给号时不写「订单号」那一格：原先把显示用的「未提供」当值记进去，更改记录读成「（空） 改成 未提供」（放行审）
    changelog.record(conn, action="create_order", entity_kind="order", entity_id=oid, order_id=oid,
                     field="订单号" if order_no else "", new=order_no, note=f"客户「{customer}」", commit=False)
    if private:
        order_private.mark_new(conn, oid, me)
    conn.commit()
    if order_no:
        # 回路账：建单时就带着号（ERP 里先开了单），当场记一笔（2026-12-15，`bll/loop_detours`）
        from bll import loop_detours

        loop_detours.number_by_hand(conn, oid, loop_detours.VIA_CREATE)
    return oid, order_no


def adopt_order(conn: sqlite3.Connection, no: str, *, customer: str = "", project_name: str = "",
                order_date: str = "", source: str = "lkd", external_ref: str = "") -> tuple[int, bool]:
    """按订单号采用一单：有就补空字段并返回 (id, False)；没有就新建返回 (id, True)。

    调用方：导入生产任务单时按「任务单号去掉 .n 后缀」认出订单号（`bll/sources/importer.adopt_order_for_sheet`）。
    已有的单只补空着的客户 / 项目 / 下单日期，**不覆盖**运营在本程序里改过的值。
    不提交——由调用方连同任务单一起提交。
    """
    problem = order_no_problem(no)
    if problem:
        raise ValueError(problem)
    no = normalize_order_no(no)
    customer = (customer or "").strip()
    project_name = (project_name or "").strip()
    row = find_order(conn, no)
    if row is not None:
        oid = int(row["id"])
        if not str(row.get("order_no") or "").strip():
            # 过渡期老客户端建的那一单（号只写在老列里）：把号填给它，不另立（见文件头「过渡期的两个例外」①）
            _claim(conn, oid, no)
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
        if sets:
            conn.execute(f"UPDATE orders SET {', '.join(sets)} WHERE id = ?", [*params, oid])
        return oid, False
    cur = conn.execute(
        "INSERT INTO orders(order_no, customer, customer_raw, project_name, status, order_date,"
        " source, external_ref) VALUES(?,?,?,?,'collecting',?,?,?)",
        (no, customer, customer, project_name, order_date, source, external_ref))
    _mirror_contract_no(conn, int(cur.lastrowid), no)
    if customer:
        try:
            from bll.sources.store import upsert_customer

            upsert_customer(conn, customer)
        except Exception:  # noqa: BLE001 - 建档失败不该拦住采用订单号
            pass
    return int(cur.lastrowid), True


def _claim(conn: sqlite3.Connection, order_id: int, no: str) -> None:
    """把号填给过渡期老客户端建的那一单（`order_no` 还空着、号只在老列里）。不提交；撞上了照没填（不抛）。"""
    from bll.store import changelog, dbapi

    try:
        cur = conn.execute("UPDATE orders SET order_no = ?, updated_at = datetime('now', '+8 hours')"
                           " WHERE id = ? AND order_no = ''", (no, int(order_id)))
    except dbapi.IntegrityError:
        return
    if int(cur.rowcount or 0):
        changelog.record(conn, action="migrate_order_no", entity_kind="order", entity_id=int(order_id),
                         order_id=int(order_id), field="订单号", old="", new=no,
                         note="照老版本写在合同号一格里的号认出来的", commit=False)
        _mirror_contract_no(conn, int(order_id), no)


def fill_order_no(conn: sqlite3.Connection, order_id: int, no: str, *, note: str = "") -> str:
    """给一张**还没有订单号**的单填上（导入带订单号的生产任务单进了这一单时用）。不提交。

    返回填上的号；这一单已经有号、号的形态不对、或这个号已经在别的单上了，什么都不做、返回空串
    （由调用方照实说）。改动进变更日志。"""
    from bll.store import changelog, dbapi

    no = normalize_order_no(no)
    if not is_order_no(no):
        return ""
    hit = find_order(conn, no)
    if hit is not None and int(hit["id"]) != int(order_id):
        return ""                    # 号在别的单上（含过渡期老客户端写在老列里的那一单）
    try:
        cur = conn.execute("UPDATE orders SET order_no = ?, updated_at = datetime('now', '+8 hours')"
                           " WHERE id = ? AND order_no = ''", (no, int(order_id)))
    except dbapi.IntegrityError:
        return ""                    # 另一台机器刚把这个号占了：照没填说
    if not int(cur.rowcount or 0):
        return ""
    _drop_extra(conn, int(order_id), no)
    changelog.record(conn, action="set_order_no", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="订单号", old="", new=no, note=note, commit=False)
    _mirror_contract_no(conn, int(order_id), no)
    return no


def _drop_extra(conn: sqlite3.Connection, order_id: int, no: str) -> None:
    """这个号成了这一单的订单号：另记的那一行（同一个号）拿掉，一个号不在两处（2026-12-12）。不提交。"""
    if no:
        _forget_extra_rows(conn, int(order_id), (no,))


def _forget_extra_rows(conn: sqlite3.Connection, order_id: int, nos=None) -> None:
    """这一单「另记的号」那几行记账（`form_drafts` 里 `order-jx:<号>`、挂在这一单上的）拿掉：`nos` 为 None 是全部、否则只拿那几个号。
    不提交。**这个模块里唯一一句删除**，只碰这一单自己另记号的记账行，不碰任何业务数据（订单、文件、料单…一行不动）——
    `tests/test_ai_no_delete.py` 只放行它（明言AI 改订单号走 `order_rename`，过确认卡片）。"""
    if nos is None:
        conn.execute("DELETE FROM form_drafts WHERE order_id = ? AND SUBSTR(form_key, 1, 9) = ?",
                     (int(order_id), EXTRA_NO_PREFIX))
        return
    for no in nos:
        if no:
            conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?",
                         (EXTRA_NO_PREFIX + no, int(order_id)))


def orders_for_selector(conn: sqlite3.Connection, names: list[str]) -> list[dict]:
    """挑一单的那几处（订单号补全、「归到哪一单」、首页挑文件夹）：某客户（names 为空 = 全部）的订单，最近的在前。"""
    clean = [n for n in (names or []) if n and n.strip()]
    conds, params = [], []
    if clean:
        conds.append(f"customer IN ({','.join('?' * len(clean))})")
        params = list(clean)
    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20，bll/auth/limits.py）：别的状态的单一律不列
    from bll.auth import limits

    cond = limits.orders_where()
    if cond:
        conds.append(cond)
    where = f" WHERE {' AND '.join(conds)}" if conds else ""
    rows = conn.execute(
        "SELECT id, order_no, customer, project_name, status, order_date, delivery_date"
        f" FROM orders{where} ORDER BY order_date DESC, id DESC", params)
    return [dict(r) for r in rows]


def order_label(order: dict) -> str:
    """选择器里一条的文字：「订单号 · 项目」；没号写「订单号未提供 · 客户 · 项目」（好认）。"""
    no = str(order.get("order_no") or "").strip()
    project = str(order.get("project_name") or "").strip()
    if no:
        return f"{no} · {project}" if project else no
    who = " · ".join(x for x in (str(order.get("customer") or "").strip(), project) if x)
    return f"订单号{NO_ORDER_NO} · {who}" if who else f"订单号{NO_ORDER_NO}"


# ---------------------------------------------------------------- 归属

def _check_order(conn: sqlite3.Connection, order_id: int | None) -> str:
    """order_id 为 None 表示取消归属；否则必须真有这一单。返回这一单的叫法（`order_said`）。"""
    if order_id is None:
        return ""
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的订单。")
    return order_said(dict(row))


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
                         field="订单", new=no or "（取消归属）", commit=False)
    conn.commit()
    n = int(cur.rowcount or 0)
    if order_id is None:
        return f"已取消 {n} 条{zh}的订单归属。"
    return f"已把 {n} 条{zh}归到{no}名下。"


def bind_files(conn: sqlite3.Connection, order_id: int | None, file_ids: list[int]) -> str:
    """文件归属**连带它解析出来的内容**一起挂：料单 / 合同 / 任务单的 order_id 同步改。

    否则「把料单文件归到单号」之后订单文书仍然没有明细——files.order_id 与
    material_lists.order_id 是两列，只改一列等于没归。

    **知识库原件不动**（2026-11-08，`customer_overview.kb_original_ids`）：原件哪一单的都不是，挂上单号它就进了那一单的
    文件夹。照实说跳过了几份；全是原件就一份都不归。
    """
    from bll.store.customer_overview import kb_original_ids

    no = _check_order(conn, order_id)
    clean = [int(i) for i in file_ids or []]
    if not clean:
        return "没有给出要归属的文件。"
    kb = kb_original_ids(conn, clean)
    if kb:
        clean = [i for i in clean if i not in kb]
        if not clean:
            return _kb_skipped_said(len(kb), alone=True)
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
                             order_id=order_id, field="订单", new=no or "（取消归属）", commit=False)
    linked = []
    if n_lists:
        linked.append(f"{n_lists} 份料单")
    if n_contracts:
        linked.append(f"{n_contracts} 份合同")
    if n_sheets:
        linked.append(f"{n_sheets} 张任务单")
    tail = f"（连带解析出的 {'、'.join(linked)}）" if linked else ""
    skipped = _kb_skipped_said(len(kb)) if kb else ""
    if order_id is None:
        return f"已取消 {n_files} 条文件的订单归属{tail}。{skipped}"
    return f"已把 {n_files} 条文件归到{no}名下{tail}。{skipped}"


def _kb_skipped_said(n: int, *, alone: bool = False) -> str:
    """`bind_files` 跳过知识库原件时那一句（2026-11-08，结果，不指路）。`alone` = 选的全是原件。"""
    if alone:
        return "这一份是知识库里的原件，没有动。" if n == 1 else f"这 {n} 份都是知识库里的原件，没有动。"
    return f"另有 {n} 份是知识库里的原件，没有动。"


def bind_chat_messages(conn: sqlite3.Connection, order_id: int | None, ids: list[int]) -> str:
    return _bind(conn, "chat_message", order_id, ids)


def bind_task_sheets(conn: sqlite3.Connection, order_id: int | None, ids: list[int]) -> str:
    """任务单归属走 links.move_task_sheets（明言AI「归到哪一单」assign_to_order 走这里；资源页那张任务单表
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
#: 这几格给人看的名字。**只此一份**（2026-12-06）：改订单那一句的结果与下面校验的原因、确认卡上「改哪一格」
#: （`bll/ai/arg_labels.FIELD_ZH` 引用这里的）都取它——原先结果句里摆的是英文列名
ORDER_FIELD_ZH = {"status": "状态", "order_date": "制单日期", "delivery_date": "交货日期",
                  "project_name": "项目名称", "customer": "客户名称"}


def order_field_zh(field: str) -> str:
    """订单上一格给人看的名字；不在能改的那几格里照原样交回（那是参数原值）。"""
    return ORDER_FIELD_ZH.get(field, field)


def order_fields_said() -> str:
    """「可改：…」那半句里的名单：状态、制单日期、交货日期、项目名称、客户名称。"""
    return "、".join(ORDER_FIELD_ZH[f] for f in ORDER_FIELDS)


def set_order_no(conn: sqlite3.Connection, order_id: int, new_no: str, *, note: str = "") -> str:
    """填 / 改 / 清一单的订单号。返回中文结果；不合规抛 ValueError（中文）。

    订单号到了（客户确认、ERP 里开了单）就靠它填进来；填错了照样能改成对的那个，或清掉（传空串）。
    只动 `orders.order_no` 这一格：名下的文件、料单、任务单、沟通记录全部靠 `order_id` 关联，一条都不用改。
    新号只核形态（`order_no_problem`）与一号一单；改动进变更日志。

    一个文件夹几个号（2026-12-12）：填上的号原先是这一单另记的，另记的那一行拿掉（一个号不在两处）；清掉订单号而这一单
    还另记着号时，另记的第一个改作订单号（「第一个是订单号」，用户拍板）。要整组改用 `set_order_numbers`。
    """
    raw = (new_no or "").strip()
    new_no = normalize_order_no(raw) if raw else ""
    if new_no:
        problem = order_no_problem(raw)
        if problem:
            raise ValueError(problem)
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError(f"没有 id 为 {order_id} 的订单。")
    old = str(row["order_no"] or "")
    if new_no == old:
        return f"订单号还是「{old or NO_ORDER_NO}」，没有改动。"
    if new_no:
        dup = find_order(conn, new_no)
        if dup is not None and int(dup["id"]) != int(order_id):
            raise ValueError(f"订单号「{new_no}」已经在另一单上了{_holder_note(dup)}，一个号只能对一单。")
    promoted = ""
    if not new_no:
        extras = extra_order_nos(conn, order_id)
        promoted = extras[0] if extras else ""
    target = new_no or promoted
    from bll.store import dbapi

    try:
        conn.execute("UPDATE orders SET order_no = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
                     (target, int(order_id)))
    except dbapi.IntegrityError as exc:
        # 库层唯一索引兜住并发撞号（另一台机器刚把同一个号填到别的单上）；说人话（铁律 6）
        conn.rollback()
        raise ValueError(f"订单号「{target}」刚被别人用掉了，一个号只能对一单。") from exc
    _drop_extra(conn, int(order_id), target)
    from bll.store import changelog

    changelog.record(conn, action="set_order_no", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="订单号", old=old, new=target,
                     note=_with_note("清掉订单号，原先另记的号改作订单号" if promoted else "", note), commit=False)
    _mirror_contract_no(conn, int(order_id), target, old)
    conn.commit()
    if new_no and not old:
        # 回路账：人给这一单填上第一个号，当场记一笔（2026-12-15，`bll/loop_detours`；旁路，记不上不拦）
        from bll import loop_detours

        loop_detours.number_by_hand(conn, int(order_id), loop_detours.VIA_FILL)
    # 老的归档目录以号命名（客户/项目/号）：号换了目录跟着改名并回写 files.archive_path（2026-09-07 审计；
    # 2026-09-15 起导入不再往这个目录里放东西，只剩老机器上的旧目录）
    moved = _move_archive_dir(conn, int(order_id), str(row["customer"] or ""),
                              str(row["project_name"] or ""), old, target) if old and target else ""
    if promoted:
        return f"订单号「{old}」已清掉，「{promoted}」现在是这一单的订单号，名下的资料一条都没动{moved}。"
    if not new_no:
        return f"订单号「{old}」已清掉，这一单现在没有订单号，名下的资料一条都没动。"
    if not old:
        return f"订单号已填上「{new_no}」，名下的资料一条都没动。"
    return f"订单号已从「{old}」改成「{new_no}」，名下的资料一条都没动{moved}。"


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
    # 只搬确实是这一单的目录（2026-10-23 放行审）：目录按「客户/项目/号」认，同客户同项目下别的单清掉过这个号、
    # 后来又被这一单填上时，那个目录是别的单的——搬了，那一单的 archive_path 全都指空。里面有别的单的文件、
    # 或这一单一份文件都没登记在里面，一律不动（这个目录只是老机器上的遗留备份）
    prefix = str(old_dir).lower()
    owners = {r["order_id"] for r in conn.execute(
        "SELECT order_id, archive_path FROM files WHERE archive_path <> ''").fetchall()
        if str(r["archive_path"] or "").lower().startswith(prefix)}
    if owners != {int(order_id)}:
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


#: 「信息N次补充完成」的中文写法（人或 AI 写进来的）
_SUPPLEMENTED_ZH_RE = re.compile(r"^信息\s*(\d+)\s*次补充完成$")


def status_code(value: str) -> str:
    """订单状态：码（collecting…）、中文名（信息收集中…）、旧码（draft / confirmed…）、「信息N次补充完成」→ 规范码；认不出回空串。
    名册只在 `bll/widgets/card_text`（`STATUS_ZH` / `LEGACY_STATUS` / `status_zh`）一处。能不能手改由 `set_status` 判，这里只认码。"""
    from bll.widgets.card_text import LEGACY_STATUS, STATUS_ZH, SUPPLEMENTED, canonical_status, supplemented_n

    v = str(value or "").strip()
    low = v.lower()
    if low in STATUS_ZH or low in LEGACY_STATUS or supplemented_n(low):
        return canonical_status(low)
    m = _SUPPLEMENTED_ZH_RE.match(v)
    if m and int(m.group(1)) > 0:
        return f"{SUPPLEMENTED}:{int(m.group(1))}"
    return next((code for code, zh in STATUS_ZH.items() if zh == v), "")


def set_status(conn: sqlite3.Connection, order_ids, status: str, *, actor: str = "") -> str:
    """人（或 AI）改一单或几单的状态（2026-10-12 用户「订单文件夹中的状态一栏现在没法调，需要有个地方调」；
    2026-10-24 状态按阶段重做，名册见 `bll/widgets/card_text`）。

    **只收能手改的那两种**（`MANUAL_STATUSES`：信息收集中 / 信息收集完全）：「信息补充中」与「信息N次补充完成」由收件箱按
    结果自动标（`bll/inbox/status_sync`），手改了下一轮就被翻回去，所以这里抛中文 ValueError 说明。码、中文名、旧码都认。
    标「信息收集完全」的每一单顺手记基线（`status_sync.write_mark`：这一刻的文件与人工答案；之后出现基线里没有的才算补充）。
    每一单改动记一笔变更日志——动作沿用 `update_order_field`（老客户端的「更改记录」认得它、翻得出中文），字段「状态」、
    改前改后写中文；库里是旧码、中文一样的（已确认 → 信息收集完全）只改写码、不记。本来就是这个码的不写、不记。
    照旧碰 `updated_at`（人改的是改动；自动标的那条路不碰，见 status_sync）。返回中文结果。
    """
    from bll.store import changelog
    from bll.store.stores import chunks, holes
    from bll.widgets.card_text import MANUAL_STATUSES, STATUS_ZH, status_zh

    allowed = "、".join(STATUS_ZH[c] for c in MANUAL_STATUSES)
    code = status_code(status)
    if not code:
        raise ValueError(f"状态「{status}」认不出，只有：{allowed}。")
    if code not in MANUAL_STATUSES:
        raise ValueError(f"「{status_zh(code)}」由程序按收件箱的结果自动标，不能手改；能手改的只有：{allowed}。")
    ids = list(dict.fromkeys(int(i) for i in (order_ids or [])))
    if not ids:
        raise ValueError("没有指定哪一单。")
    rows: dict = {}
    for part in chunks(ids):
        for r in conn.execute(f"SELECT id, order_no, customer, project_name, status FROM orders"
                              f" WHERE id IN ({holes(len(part))})", part):
            rows[int(r["id"])] = r
    changed = [i for i in ids if i in rows and str(rows[i]["status"] or "") != code]
    for part in chunks(changed):
        conn.execute(f"UPDATE orders SET status = ?, updated_at = datetime('now', '+8 hours')"
                     f" WHERE id IN ({holes(len(part))})", [code, *part])
    if code == "complete" and changed:
        from bll.inbox.status_sync import write_mark

        for i in changed:
            write_mark(conn, i, before=str(rows[i]["status"] or ""), actor=actor)
    zh = STATUS_ZH[code]
    # 中文没变的（旧码改写）不算一次变更：不记、不说「改成」
    said_changed = [i for i in changed if status_zh(rows[i]["status"]) != zh]
    for i in said_changed:
        before = str(rows[i]["status"] or "")
        changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=i, order_id=i,
                         field="状态", old=status_zh(before), new=zh, actor=actor, commit=False)
    conn.commit()
    missing = len(ids) - len(rows)
    if len(ids) == 1:
        if missing:
            raise ValueError(f"没有 id 为 {ids[0]} 的订单。")
        row = rows[ids[0]]
        who = order_said(dict(row))
        if not said_changed:
            return f"{who}的状态本来就是「{zh}」，没有改动。"
        before = str(row["status"] or "")
        return f"{who}的状态已改成「{zh}」（原为「{status_zh(before) or '未提供'}」）。"
    said = f"{len(said_changed)} 单的状态改成了「{zh}」"
    same = len(rows) - len(said_changed)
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
        return f"字段「{field}」不允许改（可改：{order_fields_said()}）"
    if field in ("order_date", "delivery_date") and value and not _DATE_RE.match(value):
        return f"{order_field_zh(field)}必须是 YYYY-MM-DD 格式（给的是「{value}」）"
    if field == "customer" and not value:
        return "客户名不能改成空——它是这一单所有单据的连接键"
    if field == "status":
        # 2026-10-12：原先写什么都进库，界面上就会摆一个认不出的英文码；2026-10-24 起只有两种能手改（`set_status` 同一道闸）
        from bll.widgets.card_text import MANUAL_STATUSES, STATUS_ZH, status_zh

        allowed = "、".join(STATUS_ZH[c] for c in MANUAL_STATUSES)
        code = status_code(value)
        if not code:
            return f"状态「{value}」认不出，只有：{allowed}"
        if code not in MANUAL_STATUSES:
            return f"「{status_zh(code)}」由程序按收件箱的结果自动标，不能手改；能手改的只有：{allowed}"
    return ""
