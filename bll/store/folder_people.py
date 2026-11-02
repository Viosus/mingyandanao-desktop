"""订单文件夹「和谁相关」：判据只此一处（2026-11-01 权限管理）。

由来
----
用户 2026-11-01：「给工厂的管理员做一个权限管理系统，管理所有业务人员和营运人员的访问权限：每一个人能看到和多少人
相关的云文件夹。」拍板「自动认 + 管理员补」「认不出和谁相关的，有范围的人看不见」。查过锦绣前程公司库（只读）：
124 个文件夹里 115 个是 ERP 助手插件建的，任务单的「业务员」、客户档案的「销售员」两格全空——
**能用的只有更改记录里「谁建的 / 谁往里放过文件」**。

相关的人 = 自动 ∪ 管理员指定
------------------------------
- **自动**：`change_log` 里挂在这一单上的这几种动作（`AUTO_ACTIONS`：建文件夹、导入文件、文件归到这一单、任务单归到
  这一单、解析入库）是谁做的。电脑版、网页版、ERP 助手插件上传都记在这里（插件直接往共库写 `import_file`）。
  别的动作（改状态、收件箱补答、补号…）不算：营运顺手补一个号，不等于这一单是他的。
- **管理员指定**：`form_drafts(form_key = "order-people", order_id = N)` 那一行的 `values_json = {"people": [...]}`
  （权限管理页「文件夹」那一格写，**零 DDL**：共库上 `erpf_app` 没有 ALTER；老客户端只按自己认得的 form_key 读，
  不会碰它）。改一次记一笔更改记录 `update_order_field`（字段「相关的人」：老客户端也翻得出中文）。

「人」的键（与账号服务 `server/scopes.py` 同一套）
------------------------------------------------
`u:<账号>`（本公司的账号）/ `n:<姓名>`（只按姓名记过的人）。令牌 `p` 里一条一个人：账号那条写成
`u:<账号>=<姓名>`（`expand_entries` 拆成 `u:账号` 与 `n:姓名` 两个键去匹配），自己恒是第一条。更改记录里 actor 的几种写法：
- `账号@机器`（电脑版）、`账号@网页`（网页版）→ `u:账号`；`本机@…`（单机、没登录）认不出；
- `姓名（账号）-erp-extension` / `-ERP 助手插件`（插件 2026-10-25 起用明之言账号登录）→ `u:账号` 与 `n:姓名`；
- `姓名-erp-extension` / `姓名-ERP 助手插件`（插件早先按 ERP 里的姓名记）→ `n:姓名`；`测试-…` 认不出；
- 光秃秃的 `erp-extension` / `ERP 助手插件`（插件早先没登录时传的）认不出；
- 只写姓名的（`某某`）→ `n:某某`。
账号服务签令牌时把每个账号的姓名也带上（`p` 里那一条写成 `u:账号=姓名`），所以早先只按姓名记的那几笔认得出是这个人。

SQL 那一截（`visible_sql`）
--------------------------
**常量拼接、不走参数、不用 LIKE**（同 `bll/auth/limits.visible_sql`：`dbapi` 对带参数的语句做 `query % args`、
把 `?` 一律换成 `%s`）——所以人的键里不许有引号、反斜杠、百分号、问号（`valid_key`，账号服务那边同一张禁字表），
认不对的键直接扔掉、不拼进去。用 `SUBSTR` / `INSTR`，两边数据库写法一致（都按字符数）。
`prefix` 给手机端那种自己写表名前缀的调用方（电脑版的 `dbapi` 自己翻表名，留空）。
"""

from __future__ import annotations

import json
import re

#: 算「和谁相关」的那几种动作
AUTO_ACTIONS = ("create_order", "import_file", "move_file", "move_task_sheet", "parse_file")
#: 管理员指定的那一行
FORM_KEY = "order-people"
#: 插件记 actor 的两种后缀（`erp-assistant-cloud-server/server.js` 的 uploadActor / displayUploader）
PLUGIN_SUFFIXES = ("-erp-extension", "-ERP 助手插件")
#: 认不出是谁的 actor（插件早先没登录、测试）
_ANONYMOUS_ACTORS = frozenset({"erp-extension", "ERP 助手插件", "本机", ""})
_ANONYMOUS_NAMES = frozenset({"测试", "本机", "ERP 用户", "管理员"})
#: 一个人最多记几个字的姓名
MAX_NAME = 32
#: 姓名里不许有的字（与账号服务 `server/scopes._BAD_NAME_CHARS` 同一张表：引号、反斜杠、百分号与问号是
#: 拼 SQL 常量的禁字——`dbapi` 对带参数的语句做 `query % args`、把 `?` 一律换成 `%s`；「@」与括号是 actor 里的分隔记号；
#: 「=」「|」是令牌 `p` 里的分隔记号）
_BAD_NAME_CHARS = set("'\"\\%@（）():`;?=|")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_PLUGIN_RE = re.compile(r"^(?P<name>.+?)（(?P<user>[^（）]+)）$")
#: 指定的人那一格里最多几个
MAX_PEOPLE = 50


def valid_key(key) -> bool:
    """一个「人」的键写得对不对（只看形状）。"""
    text = str(key or "")
    if text.startswith("u:"):
        return bool(_USERNAME_RE.match(text[2:]))
    if text.startswith("n:"):
        return valid_name(text[2:])
    return False


def valid_name(name) -> bool:
    name = str(name or "")
    if not name or name != name.strip() or len(name) > MAX_NAME:
        return False
    return not any(ch in _BAD_NAME_CHARS or ord(ch) < 32 for ch in name)


def split_entry(entry) -> tuple[str, str]:
    """令牌 `p` 里的一条 → (键, 姓名)：`u:账号=姓名` → ("u:账号", "姓名")；`u:账号` → ("u:账号", "")；
    `n:姓名` → ("n:姓名", "姓名")。写坏的回 ("", "")。"""
    text = str(entry or "").strip()
    if text.startswith("u:") and "=" in text:
        key, name = text.split("=", 1)
        if valid_key(key) and valid_name(name):
            return key, name
        return ("", "")
    if valid_key(text):
        return text, (text[2:] if text.startswith("n:") else "")
    return ("", "")


def expand_entries(entries) -> list[str]:
    """令牌 `p` 那几条 → 拿去匹配的键（账号那条拆成 `u:账号` 与 `n:姓名`），去重、照原先后；写坏的扔掉。"""
    out: list[str] = []
    for e in entries or ():
        key, name = split_entry(e)
        for k in (key, name_key(name) if key.startswith("u:") and name else ""):
            if k and k not in out:
                out.append(k)
    return out


def user_key(username) -> str:
    key = f"u:{str(username or '').strip()}"
    return key if valid_key(key) else ""


def name_key(name) -> str:
    key = f"n:{str(name or '').strip()}"
    return key if valid_key(key) else ""


def clean_keys(keys) -> list[str]:
    """写得对的键，去重、照原先后（认不对的一律扔掉，绝不拼进 SQL）。"""
    out: list[str] = []
    for k in keys or ():
        k = str(k or "").strip()
        if valid_key(k) and k not in out:
            out.append(k)
    return out


def people_of_actor(actor) -> list[str]:
    """更改记录里的一个 actor → 认得出的人（0～2 个键）。写法见文件头。"""
    a = str(actor or "").strip()
    if a in _ANONYMOUS_ACTORS:
        return []
    for suffix in PLUGIN_SUFFIXES:
        if a.endswith(suffix):
            head = a[: -len(suffix)].strip()
            m = _PLUGIN_RE.match(head)
            if m:
                return [k for k in (user_key(m.group("user")), name_key(m.group("name"))) if k]
            if head in _ANONYMOUS_NAMES:
                return []
            k = name_key(head)
            return [k] if k else []
    if "@" in a:
        user = a.split("@", 1)[0].strip()
        if not user or user == "本机":
            return []
        k = user_key(user)
        return [k] if k else []
    if a in _ANONYMOUS_NAMES:
        return []
    k = name_key(a)
    return [k] if k else []


def _lit(text: str) -> str:
    """SQL 字符串常量（键已经过 `valid_key`，里面没有引号；这里再兜一道）。"""
    return "'" + str(text).replace("'", "''") + "'"


def _actor_conds(key: str) -> list[str]:
    """一个人 → 「这一笔是他做的」那几条（拼在 change_log.actor 上）。"""
    kind, val = key[:2], key[2:]
    if kind == "u:":
        head = val + "@"
        return [f"SUBSTR(actor, 1, {len(head)}) = {_lit(head)}",
                f"INSTR(actor, {_lit('（' + val + '）-')}) > 0"]
    head = val + "（"
    return [f"actor = {_lit(val)}"] + [f"actor = {_lit(val + s)}" for s in PLUGIN_SUFFIXES] + \
        [f"SUBSTR(actor, 1, {len(head)}) = {_lit(head)}"]


def visible_sql(people, id_col: str = "id", *, prefix: str = "") -> str:
    """「这一单和这几个人里的某一个相关」那一截 SQL（不带 AND、不带参数）。一个认得对的人都没有 → `0 = 1`。"""
    keys = clean_keys(people)
    if not keys:
        return "0 = 1"
    actor = " OR ".join(c for k in keys for c in _actor_conds(k))
    actions = ", ".join(_lit(a) for a in AUTO_ACTIONS)
    manual = " OR ".join(f"INSTR(values_json, {_lit(json.dumps(k, ensure_ascii=False))}) > 0" for k in keys)
    return (f"({id_col} IN (SELECT order_id FROM {prefix}change_log WHERE order_id IS NOT NULL"
            f" AND action IN ({actions}) AND ({actor}))"
            f" OR {id_col} IN (SELECT order_id FROM {prefix}form_drafts WHERE form_key = {_lit(FORM_KEY)}"
            f" AND order_id IS NOT NULL AND ({manual})))")


def matches(actor, people) -> bool:
    """Python 这一边的同一个判据（`visible_sql` 里 actor 那一半）：用例拿它与 SQL 对拍。"""
    a = str(actor or "")
    for key in clean_keys(people):
        kind, val = key[:2], key[2:]
        if kind == "u:":
            if a.startswith(val + "@") or ("（" + val + "）-") in a:
                return True
        elif a == val or any(a == val + s for s in PLUGIN_SUFFIXES) or a.startswith(val + "（"):
            return True
    return False


# ---------------------------------------------------------------- 读：每一单相关的人

def _chunks(ids, n: int = 900):
    seq = sorted({int(i) for i in ids if i is not None})
    for k in range(0, len(seq), n):
        yield seq[k:k + n]


def auto_people(conn, order_ids=None) -> dict[int, list[str]]:
    """更改记录里认出来的：{订单 id: [人的键…]}（照第一次出现的先后）。`order_ids` 不给 = 全部。"""
    actions = ",".join("?" * len(AUTO_ACTIONS))
    base = (f"SELECT order_id, actor FROM change_log WHERE order_id IS NOT NULL AND action IN ({actions})")
    rows: list = []
    if order_ids is None:
        rows = list(conn.execute(base + " ORDER BY id", AUTO_ACTIONS).fetchall())
    else:
        for part in _chunks(order_ids):
            rows += list(conn.execute(base + f" AND order_id IN ({','.join('?' * len(part))}) ORDER BY id",
                                      (*AUTO_ACTIONS, *part)).fetchall())
    out: dict[int, list[str]] = {}
    for r in rows:
        keys = people_of_actor(r["actor"])
        if not keys:
            continue                      # 认不出是谁的那一笔：这一单不因为它就算「和谁相关」
        got = out.setdefault(int(r["order_id"]), [])
        for k in keys:
            if k not in got:
                got.append(k)
    return out


def _parse_manual(raw) -> list[str]:
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    return clean_keys(data.get("people") or [])[:MAX_PEOPLE]


def manual_people(conn, order_ids=None) -> dict[int, list[str]]:
    """管理员指定的：{订单 id: [人的键…]}。"""
    base = "SELECT order_id, values_json FROM form_drafts WHERE form_key = ? AND order_id IS NOT NULL"
    rows: list = []
    if order_ids is None:
        rows = list(conn.execute(base, (FORM_KEY,)).fetchall())
    else:
        for part in _chunks(order_ids):
            rows += list(conn.execute(base + f" AND order_id IN ({','.join('?' * len(part))})",
                                      (FORM_KEY, *part)).fetchall())
    out: dict[int, list[str]] = {}
    for r in rows:
        keys = _parse_manual(r["values_json"])
        if keys:
            out[int(r["order_id"])] = keys
    return out


def set_manual(conn, order_ids, people, *, said_people: str = "") -> int:
    """把这几单「管理员指定的人」整份换成 `people`（给空 = 清掉）。返回改了几单。

    每单记一笔更改记录（`update_order_field`、字段「相关的人」）：`said_people` 是写进记录里给人看的那一串
    （调用方按姓名拼好的；不给就照键写）。写库失败往外抛（调用方说原因），**记更改记录失败不拦**（同 `changelog.record`）。
    """
    from bll.store import changelog

    keys = clean_keys(people)[:MAX_PEOPLE]
    ids = sorted({int(i) for i in order_ids if i is not None})
    if not ids:
        return 0
    have = manual_people(conn, ids)
    text = json.dumps({"people": keys}, ensure_ascii=False)
    shown_new = said_people or "、".join(keys) or "（没有）"
    changed = 0
    for oid in ids:
        old = have.get(oid, [])
        if old == keys:
            continue
        row = conn.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id = ? ORDER BY id LIMIT 1",
                           (FORM_KEY, oid)).fetchone()
        if keys:
            if row is None:
                conn.execute("INSERT INTO form_drafts (form_key, order_id, title, values_json, updated_at)"
                             " VALUES (?, ?, '', ?, datetime('now', '+8 hours'))", (FORM_KEY, oid, text))
            else:
                conn.execute("UPDATE form_drafts SET values_json = ?, updated_at = datetime('now', '+8 hours')"
                             " WHERE id = ?", (text, int(row["id"])))
        elif row is not None:
            conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (FORM_KEY, oid))
        changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=oid, order_id=oid,
                         field="相关的人", old="、".join(old) or "（没有）", new=shown_new, commit=False)
        changed += 1
    conn.commit()
    return changed


def order_people(conn, order_ids=None) -> dict[int, tuple[list[str], list[str]]]:
    """{订单 id: (自动认出的, 管理员指定的)}；两样都没有的单不在里面（= 认不出和谁相关）。"""
    auto = auto_people(conn, order_ids)
    manual = manual_people(conn, order_ids)
    out: dict[int, tuple[list[str], list[str]]] = {}
    for oid in set(auto) | set(manual):
        out[oid] = (auto.get(oid, []), manual.get(oid, []))
    return out


def seen_names(conn) -> list[str]:
    """更改记录与指定里出现过的全部人（键），给权限管理页凑「人」的名单（再与账号服务的名单合并）。"""
    out: list[str] = []
    for keys in list(auto_people(conn).values()) + list(manual_people(conn).values()):
        for k in keys:
            if k not in out:
                out.append(k)
    return out
