"""待录入单：一份已制合同要录进 ERP 的那一份值，以及程序直连 ERP 录到哪一步（2026-10-24 起，2026-12-09、12-12 改）。

由来：2026-10-24 起整理页转出合同 / 订单之后能存成「等人录进 ERP」的一条，由 ERP 助手插件（浏览器扩展）录；
2026-11-17 起电脑版直连 ERP 录（`bll/erp_api/`），2026-11-20 起只录这一单「已制合同」里的合同。**ERP 助手插件
2026-12-08 起全部电脑卸载弃用**，12-09 整理页给插件存待录入单那一路（右键 / 那颗「录入 ERP」）删了；现在这一条
只由资源页「录进 ERP」读已制合同时存（`activity/erp_push_flow.py`、`bll/erp_api/from_contract.py`）、直连录的时候记进度。
录进 ERP 时手上没有 JX 号——存的是**单据里的值**（客户、项目、日期、加工要求、逐片），不是 ERP 的号。

存在哪
------
`form_drafts(order_id)`——同 `bll/forms.py` 的草稿表，零 DDL（共库上 `erpf_app` 没有建表权）。
**2026-12-12 起一份已制合同一条**（用户：「一个订单文件夹可以对应几个 ERP 的订单号，文件夹里几份已制合同各录一次 ERP，
录出来的号都记在这个文件夹上」）：

- `form_key = "erp-entry"`（老的那一行，`FORM_KEY`）**照旧在、照旧是老版本唯一认的那一行**：1.31.0 及以前（含 Win7）只看它
  与订单号。它永远归这个文件夹里第一份拿到 JX 号的已制合同；
- 别的已制合同各一行 `form_key = "erp-entry:<files.id>"`（`file_key`），值的形状一样；
- 每一行多记 `final_id`（这一行是哪一份已制合同的）。老版本存的时候整份重拼、不带这一格，所以老那一行没有 `final_id` 的照
  `source_file` 与已制合同的文件名认（恰好一份对得上才算，`owner_of`），认不出就是「不知道是哪一份的」。
- **不在一行里放一张表**（{文件: 进度}）：老版本 `save` 整份重拼，表里别的几份的进度会被悄悄扔掉。
- **几份合成一张录**（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」，拍板
  「合成一张、各录一张两样都要，挑几份时人定」）：合成的那一张记在第一份（`final_id`）那一行，`final_ids` 记全这几份；
  别的几份不另占一行（存的时候它们自己那一行没号就删掉）。这一行有了号或录完了，那几份都算它的（`_holder`）：
  录到哪儿、录出来的号都照这一行；**有了号的那一张只许同样那几份接着录**（`plan_group`）——单独录其中一份、换几份合，
  ERP 里就是同一批玻璃录两遍。只一份单独录到一半的，可以再合进几份接着录那一张（那一份排第一）。

**护住老版本的一条**：这个文件夹里只要有一份已制合同在 ERP 里有了号、还没写回文件夹，老那一行就得写着一个号（录到一半）
或已录完——老版本只看老那一行与订单号，于是它永远不会给这个文件夹再录一张。做法在 `_slot`：老那一行还空着（没号、没录完）
时，谁先存谁占它（原先占着它的那一份挪去自己那一行）；老那一行写着号了，后来的各存各的那一行。

`values_json` 里：

    status      pending（待录入）/ filled（程序直连 ERP 录到一半；2026-12-08 之前也是插件「开始录了」）/ done（录完、JX 已写回）
    erp_state   程序直连 ERP 录到哪一步（{djno, djid, step}，`bll/erp_api/order_push`）：JX 号一拿到就记，接着录同一张
    layout      contract / contract_flat / order（哪一种单据转出来的）
    final_id    这一行是哪一份已制合同的（files.id，2026-12-12 起）
    final_ids   几份合成一张录的那几份（第一份就是 `final_id`；单份录的不记，2026-12-14）
    customer / customer_no / project_name / salesman / order_date / delivery_date / delivery_mode
    requirements  加工要求，一行一条（列表）
    items       逐片 [{glass_no, product_config, width_mm, height_mm, qty, area_m2, unit_price, amount}]
    contract_extras  附加计费 [{name, qty, unit, unit_price, amount}]（副框按米、孔按个……）
    total_qty / total_area / total_amount / deposit / balance  合计与定金余款（单据上印的那几个数）
    source_file 转出来的那份文件名；saved_by / saved_at；开始录 entering_by / entering_at；录完之后 order_no / done_by / done_at / erp

（原先读的另一头还有插件的云端服务 `erp-assistant-cloud-server/lib/erp_entries.js`，插件弃用之后没人读了；
服务器上 8791 那个实例还在跑，键名照旧别乱改，免得哪天有人重开插件读坏。）

口径
----
- **一个数都不编**（铁律 3）：值全部原样取自读出来的已制合同（`bll/erp_api/from_contract.py`），缺的就空着；
  `customer_no` 只从本机「客户资料」（`customers.customer_no`，ERP 客户编号）按客户名查（`customer_no_for`），查不到空着。
- **存之前要人确认**（铁律 2）：资源页「录进 ERP」那一窗就是确认（窗里摆着要录的每一格）。
- 存了只说结果（铁律 12）：「已存为待录入单：…」；没有当前单就不存、说原因。
- 纯 bll、零 Qt（铁律 9）。

- **哪一份录过就不再录那一份**（2026-12-12 起按份认，`save(file_id=)`）：这一份已制合同录完了（done）就不存、说「已经录进
  ERP 了」。这个文件夹上有认不出是哪一份录出来的号（人手填的、老版本录的而认不出是哪一份、那一份已经移出已制合同）时
  不替人定：不存，由界面问「照样录成一张新单？」（`numbered_ok=True` 才存，`unaccounted_numbers` 给那几个号）。
  不给 `file_id` 的照旧按整个文件夹认（老口径）：这一单已经有订单号就不存。
"""

from __future__ import annotations

import json
import sqlite3

from bll import clock

#: 老的那一行的 `form_drafts.form_key`（同已弃用的插件服务 `lib/erp_entries.js` 那一份；老版本只认它）
FORM_KEY = "erp-entry"
#: 一份已制合同一行的那几行的键前缀（`erp-entry:<files.id>`，2026-12-12）；`SUBSTR(form_key, 1, 10)` 认它
FILE_KEY_PREFIX = "erp-entry:"
STATUS_ZH = {"pending": "待录入", "filled": "正在录 ERP", "done": "已录入"}
#: 「已制合同」那几行没有文件名时摆的字（`customer_overview._shape_file`）
_NO_NAME = "未提供"


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def file_key(file_id) -> str:
    """这一份已制合同自己那一行的键。"""
    return f"{FILE_KEY_PREFIX}{int(file_id)}"


def _key_file(key: str) -> int | None:
    """`erp-entry:<files.id>` 那一行是哪一份；别的键回 None（老那一行要看 `owner_of`）。"""
    key = str(key or "")
    if not key.startswith(FILE_KEY_PREFIX):
        return None
    try:
        return int(key[len(FILE_KEY_PREFIX):])
    except ValueError:
        return None


def _fid(file_id) -> int | None:
    """调用方交来的文件编号：认不出（空、真假、不是数）回 None。"""
    if file_id in (None, "") or isinstance(file_id, bool):
        return None
    try:
        return int(file_id)
    except (TypeError, ValueError):
        return None


def customer_no_for(conn: sqlite3.Connection, customer: str) -> str:
    """本机「客户资料」里这家的 ERP 客户编号；没录过、名字对不上就空串（不猜）。"""
    name = _s(customer)
    if not name or conn is None:
        return ""
    from bll.store.customers import get_customer

    row = get_customer(conn, name)
    return _s((row or {}).get("customer_no"))


def _actor() -> str:
    from bll.store.changelog import actor_name

    return actor_name()


def _norm(no) -> str:
    from bll.store.order_ops import normalize_order_no

    return normalize_order_no(_s(no)) if _s(no) else ""


# ---------------------------------------------------------------- 一份已制合同一行（2026-12-12）

def _rows(conn: sqlite3.Connection, order_id) -> dict:
    """这一单的待录入单那几行：{form_key: 值}（一条查询；同一个键几行时取最早那一行，同 `forms.save_draft` 认的那一行）。"""
    if order_id is None:
        return {}
    rows = conn.execute("SELECT form_key, values_json FROM form_drafts WHERE order_id = ?"
                        " AND (form_key = ? OR SUBSTR(form_key, 1, 10) = ?) ORDER BY id",
                        (int(order_id), FORM_KEY, FILE_KEY_PREFIX)).fetchall()
    out: dict = {}
    for r in rows:
        key = str(r["form_key"] or "")
        if key in out:
            continue
        try:
            values = json.loads(r["values_json"] or "{}")
        except ValueError:
            values = {}
        out[key] = values if isinstance(values, dict) else {}
    return out


def _final_names(conn: sqlite3.Connection, order_id) -> dict:
    """这一单「已制合同」里那几份：{files.id: 文件名}（文件名的取法只此一份，`bll/ai/tools.name_of`）。"""
    if order_id is None:
        return {}
    from bll.ai.tools import name_of
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    rows = conn.execute("SELECT id, src_path, archive_path, oss_key FROM files WHERE order_id = ? AND doc_kind = ?"
                        " ORDER BY id DESC", (int(order_id), FINAL_CONTRACT_KIND)).fetchall()
    return {int(r["id"]): name_of(dict(r)) for r in rows}


def _names_of(finals) -> dict:
    """调用方交来的已制合同：{编号: 文件名}、或那几行（`final_contract_rows` 的形状，`id` + `file_name` / `name`）。"""
    if isinstance(finals, dict):
        return {int(k): _s(v) for k, v in finals.items()}
    out = {}
    for row in finals or ():
        if not isinstance(row, dict) or row.get("id") is None:
            continue
        name = _s(row.get("file_name") or row.get("name"))
        out[int(row["id"])] = "" if name == _NO_NAME else name     # 没名字的那一行摆的是「未提供」，不拿它去对
    return out


def owner_of(values: dict | None, finals) -> int | None:
    """老的那一行是哪一份已制合同的：记着 `final_id` 的照它（新版本存的）；没有的照 `source_file` 与已制合同的文件名，
    恰好一份对得上才算（老版本存的）；认不出回 None。`finals`：{编号: 文件名} 或那几行。"""
    if not isinstance(values, dict):
        return None
    fid = _fid(values.get("final_id"))
    if fid is not None:
        return fid
    source = _s(values.get("source_file"))
    if not source:
        return None
    hits = [fid for fid, name in _names_of(finals).items() if name and name == source]
    return hits[0] if len(hits) == 1 else None


def entry_numbers(values: dict | None) -> list[str]:
    """这一行录出来的 JX 号：录完的照 `erp.parts`（分几单录的）或 `order_no`；没录完的照记账里拿到的号（`erp_state` 的 djno
    与每一单的 djno）。折过、去重；没有回 []。"""
    values = values if isinstance(values, dict) else {}
    raw: list = []
    if _s(values.get("status")) == "done":
        erp = values.get("erp") if isinstance(values.get("erp"), dict) else {}
        raw = [p.get("djno") for p in erp.get("parts") or [] if isinstance(p, dict)]
        if not any(_s(x) for x in raw):
            raw = [values.get("order_no") or erp.get("djno")]
    else:
        state = values.get("erp_state") if isinstance(values.get("erp_state"), dict) else {}
        raw = [state.get("djno")]
        parts = state.get("parts")
        parts = list(parts.values()) if isinstance(parts, dict) else list(parts or [])
        raw += [p.get("djno") for p in parts if isinstance(p, dict)]
    out: list[str] = []
    for no in raw:
        n = _norm(no)
        if n and n not in out:
            out.append(n)
    return out


def _status(values: dict | None) -> str:
    return _s((values or {}).get("status")) if isinstance(values, dict) else ""


def members_of(values: dict | None) -> list[int]:
    """这一行录的是哪几份已制合同：几份合成一张录的照 `final_ids`（第一份是 `final_id`，2026-12-14）；单份录的就是
    `final_id` 那一份；都没记（老版本存的）回 []。"""
    values = values if isinstance(values, dict) else {}
    out: list[int] = []
    own = _fid(values.get("final_id"))
    if own is not None:
        out.append(own)
    for raw in values.get("final_ids") or ():
        fid = _fid(raw)
        if fid is not None and fid not in out:
            out.append(fid)
    return out


def _entered(values: dict | None) -> bool:
    """这一行在 ERP 里有单了：录完了，或录到一半记下了号。"""
    return _status(values) == "done" or bool(entry_numbers(values))


def _owner_of_key(key: str, values: dict | None, finals) -> int | None:
    return owner_of(values, finals) if key == FORM_KEY else _key_file(key)


def _holder(rows: dict, finals, fid: int) -> str | None:
    """这一份被合进了哪一行（2026-12-14 几份合成一张录）：别的一份那一行的 `final_ids` 里有它、那一行在 ERP 里有单了。
    没号的那种不算（还没录出东西，这一份照样能单独录、能另合）。没有回 None。"""
    for key, values in rows.items():
        if fid in members_of(values) and _owner_of_key(key, values, finals) != fid and _entered(values):
            return key
    return None


def _resolve(rows: dict, finals, fid: int) -> str | None:
    """这一份已制合同的待录入单在哪一行（不连库）：老那一行是它的 → 老那一行；它自己那一行在 ERP 里有单了 → 那一行；
    它合进了别的一份那一行、那一行有单了 → 那一行（`_holder`，2026-12-14）；它自己那一行在 → 那一行；
    老那一行认不出是哪一份的、又没录完 → 老那一行（照原先一单一份接着用）；都不是 → None。"""
    legacy = rows.get(FORM_KEY)
    owner = owner_of(legacy, finals) if legacy is not None else None
    if legacy is not None and owner == fid:
        return FORM_KEY
    own = file_key(fid)
    if own in rows and _entered(rows[own]):
        return own
    held = _holder(rows, finals, fid)
    if held:
        return held
    if own in rows:
        return own
    if legacy is not None and owner is None and _status(legacy) != "done":
        return FORM_KEY
    return None


def key_of(conn: sqlite3.Connection, order_id, file_id) -> str | None:
    """这一份已制合同的待录入单的键（见 `_resolve`）；不给 `file_id` 是老那一行（老口径）。"""
    fid = _fid(file_id)
    if fid is None:
        return FORM_KEY
    rows = _rows(conn, order_id)
    return _resolve(rows, _finals_if_needed(conn, order_id, rows), fid)


def _finals_if_needed(conn: sqlite3.Connection, order_id, rows: dict) -> dict:
    """认老那一行是哪一份要不要列已制合同：老那一行记着 `final_id`（新版本存的）、或没写 `source_file` 的不用列
    （录的时候每一步记账都要认一次，少一条查询）。"""
    legacy = rows.get(FORM_KEY)
    if legacy is None or _fid(legacy.get("final_id")) is not None or not _s(legacy.get("source_file")):
        return {}
    return _final_names(conn, order_id)


def _key_for(conn: sqlite3.Connection, order_id, file_id) -> str:
    """写进度那几处用的键：认得出的那一行；认不出（还没存过）就是这一份自己那一行。"""
    fid = _fid(file_id)
    if fid is None:
        return FORM_KEY
    return key_of(conn, order_id, fid) or file_key(fid)


def _slot(rows: dict, finals, fid: int) -> tuple:
    """存这一份时写进哪一行：(键, 这一份原来那一份的值, 老那一行要挪去的键或 None)。见文件头「护住老版本的一条」。
    **「原来那一份的值」与 `_resolve` 认的那一行同一份**（录进 ERP 那一窗照 `load` 摆「接着录 JX…」，存的时候接着录的必须就是那一张；
    2026-12-12 复核：原先这里先认老那一行，它自己那一行还空着、老那一行写着别人录到一半的号时，窗里没说「接着录」，存的时候却接着录了那张）：
    - 老那一行是它的 → 老那一行；
    - 它自己那一行在：老那一行还空着（没号、没录完）而它自己这一行也还没号 → 它占老那一行（值照它自己那一行，原先占着老那一行的
      那一份挪去自己那一行）；别的 → 它自己那一行（老那一行写着别的一份、或认不出是哪一份的号，一律不接）；
    - 它自己那一行不在、老那一行认不出是哪一份的又没录完 → 老那一行（照原先一单一份接着用，号照接着录；窗里照 `load` 摆着）；
    - 老那一行没有、或还空着 → 它占老那一行，原先占着的那一份挪去自己那一行；
    - 别的（老那一行写着别的一份的号、或已录完）→ 它自己那一行。"""
    legacy = rows.get(FORM_KEY)
    own_key = file_key(fid)
    own = rows.get(own_key)
    owner = owner_of(legacy, finals) if legacy is not None else None
    if legacy is not None and owner == fid:
        return FORM_KEY, legacy, None
    legacy_empty = legacy is None or (not entry_numbers(legacy) and _status(legacy) != "done")

    def _take_legacy(values: dict) -> tuple:
        move = file_key(owner) if legacy is not None and owner is not None and owner != fid else None
        if move in rows:
            move = None                       # 那一份自己那一行已经在（不该有）：以它为准，老那一行这份不挪
        return FORM_KEY, values, move

    if own is not None:
        if legacy_empty and not entry_numbers(own) and _status(own) != "done":
            return _take_legacy(own)
        return own_key, own, None
    if legacy is not None and owner is None and _status(legacy) != "done":
        return FORM_KEY, legacy, None
    if legacy_empty:
        return _take_legacy({})
    return own_key, {}, None


def _accounted(rows: dict, finals) -> set:
    """还在已制合同里的那几份录出来的号（折过）。几份合成一张录的，其中哪一份还在就算（2026-12-14）。"""
    names = _names_of(finals)
    out: set = set()
    for key, values in rows.items():
        owner = _owner_of_key(key, values, names)
        if any(fid in names for fid in ([owner] if owner is not None else []) + members_of(values)):
            out |= set(entry_numbers(values))
    return out


def unaccounted_numbers(conn: sqlite3.Connection, order_id) -> list[str]:
    """这个文件夹上认不出是哪一份已制合同录出来的号（人手填的、老版本录的而认不出是哪一份、那一份已经移出已制合同）。
    有的话再录一份之前要人点头（「照样录成一张新单？」，`save(numbered_ok=True)`）。"""
    if order_id is None:
        return []
    from bll.store.order_ops import order_numbers

    numbers = order_numbers(conn, order_id)
    if not numbers:
        return []
    done = _accounted(_rows(conn, order_id), _final_names(conn, order_id))
    return [n for n in numbers if _norm(n) not in done]


def file_states(conn: sqlite3.Connection, order_id, finals=None) -> dict:
    """这一单每一份已制合同录 ERP 录到哪儿：{files.id: {"status": pending / filled / done / 空, "numbers": [录出来的号],
    "approval": 录完了审核没走完, "with": 和它合成一张录进 ERP 的另外几份（照先后；没有是 []，2026-12-14）}}。
    `finals` 不给就照库里列（{编号: 文件名} 或 `final_contract_rows` 那几行都认）。"""
    if order_id is None:
        return {}
    names = _final_names(conn, order_id) if finals is None else _names_of(finals)
    rows = _rows(conn, order_id)
    out = {}
    for fid in names:
        key = _resolve(rows, names, fid)
        values = rows.get(key) if key else None
        values = values if isinstance(values, dict) else {}
        together = members_of(values) if _entered(values) else []
        out[fid] = {"status": _status(values), "numbers": entry_numbers(values),
                    "approval": bool(approval_pending(values)),
                    "with": [i for i in together if i != fid] if fid in together else []}
    return out


def _group_said(name: str, others: list[str], numbers, done: bool) -> str:
    """这一份和别的几份合成一张录过 / 录到一半：这一次挑的几份和那一张不一样，不录（只说原因，铁律 12）。"""
    nos = "、".join(_s(n) for n in numbers or [] if _s(n))
    tail = f"（{nos}）" if nos else ""
    who = "".join(f"「{o}」" for o in others) or "别的已制合同"
    if done:
        return f"「{name}」已经和{who}合成一张录进 ERP 了{tail}，没有再录。"
    return f"「{name}」和{who}合成一张录到一半{tail}，没有录进 ERP。"


def plan_group(conn: sqlite3.Connection, order_id, file_ids) -> tuple[list[int], str]:
    """录进 ERP 之前核这一次挑的这几份（一份或几份合成一张，2026-12-14）：交回 (先后, 不录的原因或空串)。
    第一份是记账那一行的主人：单独录到一半的那一份排第一（合进来的几份接着录那一张）；同样那几份合成一张录过的照那一次的先后。
    不录：有一份不在这一单的已制合同里；有一份已经在 ERP 里有单（单独录完了、或和别的几份合成一张录过 / 录到一半），
    这一次挑的几份又和那一张不一样——ERP 里就是同一批玻璃录两遍。单独录完了的那一份单独再点照旧由录的那一串说「已经录进 ERP 了」。"""
    ids: list[int] = []
    for raw in file_ids or ():
        fid = _fid(raw)
        if fid is not None and fid not in ids:
            ids.append(fid)
    if not ids:
        return [], final_problem(conn, order_id, None)      # 没点名哪一份：照「不在已制合同里」那一句说
    for fid in ids:
        problem = final_problem(conn, order_id, fid)
        if problem:
            return ids, problem
    return _group_problem(_rows(conn, order_id), _final_names(conn, order_id), ids)


def _group_problem(rows: dict, finals: dict, ids: list[int]) -> tuple[list[int], str]:
    """`plan_group` 不连库的那一半（已制合同那一道之外的几条）。"""
    lead = lead_key = None
    for fid in ids:
        key = _resolve(rows, finals, fid)
        values = rows.get(key) if key else None
        if not _entered(values) or (lead_key is not None and key == lead_key):
            continue
        was = members_of(values) if len(members_of(values)) > 1 else [fid]
        if set(was) == set(ids):
            lead, lead_key = was[0], key
            continue
        name = finals.get(fid) or _s(values.get("source_file"))
        done = _status(values) == "done"
        if len(was) > 1:
            others = [finals[o] for o in was if o != fid and finals.get(o)]     # 移出了已制合同的那几份不点名
            return ids, _group_said(name, others, entry_numbers(values), done)
        if done:
            return ids, pushed_said(name, entry_numbers(values))
        if lead is None:
            lead, lead_key = fid, key
            continue
        nos = "、".join(entry_numbers(values))
        return ids, f"「{name}」单独录到一半（{nos}），没有录进 ERP。"
    if lead is not None:
        ids = [lead] + [i for i in ids if i != lead]
    return ids, ""


def attach_states(conn: sqlite3.Connection, order_id, final_rows: list) -> list:
    """给「已制合同」那几行（`customer_overview.final_contract_rows`）记上录 ERP 录到哪儿：`erp_status`（pending / filled /
    done / 空）、`erp_nos`（录出来的号）、`erp_waiting`（录完了审核没走完）。一条查询；就地改、也交回那几行。"""
    rows = [r for r in final_rows or [] if isinstance(r, dict) and r.get("id") is not None]
    if not rows or order_id is None:
        return final_rows
    states = file_states(conn, order_id, rows)
    for row in rows:
        got = states.get(int(row["id"])) or {}
        row["erp_status"] = got.get("status", "")
        row["erp_nos"] = list(got.get("numbers") or [])
        row["erp_waiting"] = bool(got.get("approval"))
    return final_rows


def finals_left(final_rows, numbers) -> int:
    """「已制合同」里还有几份没录进 ERP（订单助手按它判还要不要提「录进 ERP」）。纯函数。
    文件夹上有认不出是哪一份录出来的号（人手填的）就当 0（不替人催）；那几行没经过 `attach_states` 的回 -1（不知道）。"""
    rows = [r for r in final_rows or [] if isinstance(r, dict)]
    if any("erp_status" not in r for r in rows):
        return -1
    known: set = set()
    for r in rows:
        known |= {_norm(n) for n in r.get("erp_nos") or [] if _s(n)}
    if any(_norm(n) not in known for n in numbers or [] if _s(n)):
        return 0
    return sum(1 for r in rows if _s(r.get("erp_status")) != "done")


def entries(conn: sqlite3.Connection, order_id) -> list[dict]:
    """这一单所有的待录入单（老那一行在前，别的照存的先后）：值的列表。给要把几份合起来看的地方（返利明细的返利平方单价）。"""
    rows = _rows(conn, order_id)
    keys = ([FORM_KEY] if FORM_KEY in rows else []) + [k for k in rows if k != FORM_KEY]
    return [rows[k] for k in keys]


def pushed_said(name: str, numbers) -> str:
    """这一份已制合同已经录过 ERP 了：不再录那一句（只说原因，铁律 12）。"""
    nos = "、".join(_s(n) for n in numbers or [] if _s(n))
    who = f"「{_s(name)}」" if _s(name) else "这一份已制合同"
    return f"{who}已经录进 ERP 了（{nos}），没有再录。" if nos else f"{who}已经录进 ERP 了，没有再录。"


# ---------------------------------------------------------------- 存、读、记进度

def save(conn: sqlite3.Connection, order_id, draft: dict, *, title: str = "", file_id=None,
         numbered_ok: bool = False, members=None) -> tuple[int, str]:
    """存成待录入单。返回 (草稿 id, 一句结果)。没有当前单抛 ValueError（调用方照实说）。

    - 给了 `file_id`（这一份已制合同，2026-12-12 起）：存进它那一行（`_slot`）；这一份已经录完了不存
      （`pushed_said`）；这个文件夹上有认不出是哪一份录出来的号、又没 `numbered_ok` 的不存（`erp_text.has_order_no`）。
    - `members`：几份合成一张录的那几份（含 `file_id`，2026-12-14）：先过 `plan_group`（有一份在 ERP 里有单、这几份又和那一张
      不一样的不存），记进 `final_ids`；另外几份自己那一行没号的删掉（这一张替了它们）。只一份的同不给。
    - 不给：老口径（整个文件夹一份，老那一行），这一单已经有订单号就不存。
    同一份原来那一份换成这一份；上一次录到一半记下的 JX 号照留。"""
    if order_id is None:
        raise ValueError("没有当前单，没有存待录入单。")
    from bll.forms import load_draft, save_draft

    oid = int(order_id)
    fid = _fid(file_id)
    move = drop_own = None
    group: list[int] = []
    drops: list[str] = []
    if fid is not None:
        group = list(dict.fromkeys([fid] + [m for m in (_fid(x) for x in members or ()) if m is not None]))
    if fid is None:
        from bll.store.order_ops import order_no_of

        # 这一单已经有订单号 = ERP 里已经有这一单：再录就是 ERP 里两张单（2026-11-02 自动制单之后这一条要紧）
        has_no = order_no_of(conn, oid)
        if has_no:
            raise ValueError(f"这一单已经有订单号 {has_no}，没有存待录入单。")
        key = FORM_KEY
        before, _when = load_draft(conn, FORM_KEY, order_id=oid)
    else:
        rows = _rows(conn, oid)
        finals = _final_names(conn, oid)
        order, problem = _group_problem(rows, finals, group)
        if problem:
            raise ValueError(problem)
        if order and order[0] != fid:
            # 单独录到一半的那一份不是这一次的第一份：存进第一份那一行就是 ERP 里另建一张、那一张也留着（调用方照 `plan_group` 排）
            lead = order[0]
            held = rows.get(_resolve(rows, finals, lead) or "")
            raise ValueError(f"「{finals.get(lead) or ''}」单独录到一半（{'、'.join(entry_numbers(held))}），没有录进 ERP。")
        for other in group[1:]:
            # 合进来的那几份：自己那一行（老那一行是它的也算）还没号的删掉——这一张替了它们；有号的 `plan_group` 已经拦下
            legacy = rows.get(FORM_KEY)
            for k in (file_key(other), FORM_KEY if legacy is not None and owner_of(legacy, finals) == other else None):
                if k and k in rows and not _entered(rows[k]):
                    drops.append(k)
                    rows.pop(k)
        key, before, move = _slot(rows, finals, fid)
        if _status(before) == "done":
            raise ValueError(pushed_said(finals.get(fid) or _s(before.get("source_file")), entry_numbers(before)))
        if not numbered_ok:
            from bll.store.order_ops import order_numbers
            from bll.widgets import erp_text

            done = _accounted(rows, finals)
            left = [n for n in order_numbers(conn, oid) if _norm(n) not in done]
            if left:
                raise ValueError(erp_text.has_order_no("、".join(left)))
        if key == FORM_KEY and file_key(fid) in rows:
            drop_own = file_key(fid)
    before = before if isinstance(before, dict) else {}
    payload = dict(draft or {})
    payload["status"] = "pending"
    # 上一次直连 ERP 录到一半（拿到了 JX 号、也许建了销售合同）：号照留、状态照旧是「正在录」——
    # 不然再存一次就把号丢了，再录就是 ERP 里两张单（2026-11-18）
    if before.get("status") == "filled" and isinstance(before.get("erp_state"), dict):
        payload["erp_state"] = dict(before["erp_state"])
        payload["status"] = "filled"
    payload["saved_by"] = _actor()
    payload["saved_at"] = clock.now_str()
    for k in ("order_no", "done_by", "done_at", "filled_by", "filled_at", "entering_by", "entering_at", "erp",
              "final_id", "final_ids"):
        payload.pop(k, None)
    if fid is not None:
        payload["final_id"] = fid
    if len(group) > 1:
        payload["final_ids"] = group
    name = title or " ".join(x for x in (payload.get("customer"), payload.get("project_name")) if x) or "待录入单"
    for k in drops:
        conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (k, oid))
    if move:
        # 老那一行原先那一份（没号、没录完）挪去它自己那一行：这一份占老那一行（见文件头「护住老版本的一条」）
        conn.execute("UPDATE form_drafts SET form_key = ? WHERE form_key = ? AND order_id = ?", (move, FORM_KEY, oid))
    if drop_own:
        conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (drop_own, oid))
    did = save_draft(conn, key, payload, order_id=oid, title=name)     # 连同上面挪的、删的一起提交
    said = f"已存为待录入单：{name}，{len(payload.get('items') or [])} 行明细。"
    if before:
        said += "这一单原来那份待录入单已换成这一份。"
    return did, said


def final_contract_ids(conn: sqlite3.Connection, order_id) -> list[int]:
    """这一单「已制合同」里放着的那几份的文件编号（新的在前；同 `customer_overview.final_contract_rows` 那条判据：
    挂在这一单上、单据类型是已制合同）。"""
    if order_id is None:
        return []
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    rows = conn.execute("SELECT id FROM files WHERE order_id = ? AND doc_kind = ? ORDER BY id DESC",
                        (int(order_id), FINAL_CONTRACT_KIND)).fetchall()
    return [int(r["id"]) for r in rows]


def final_problem(conn: sqlite3.Connection, order_id, file_id) -> str:
    """录进 ERP 只认这一单「已制合同」里放着的合同（2026-11-20 用户：「改成已制合同里面放了最终合同以后才能录入erp
    就行了」）：要录的那一份（`file_id`）得是这一单已制合同里的一份。能录回空串，不能回一句（带句号）。
    `activity/erp_push_flow.py` 读 ERP 之前、真录之前各问一次；资源页、明言AI 那几个入口也只交已制合同来。"""
    from bll.widgets import erp_text

    if order_id is None:
        return "没有当前单，没有录进 ERP。"
    ids = final_contract_ids(conn, order_id)
    if not ids:
        return erp_text.NO_FINAL
    return "" if _fid(file_id) in ids else erp_text.NOT_FINAL


def load(conn: sqlite3.Connection, order_id, *, file_id=None) -> dict:
    """这一单的待录入单（值）；没有回 {}。给了 `file_id` 是那一份已制合同的（`key_of`），不给是老那一行。"""
    if order_id is None:
        return {}
    fid = _fid(file_id)
    if fid is None:
        from bll.forms import load_draft

        values, _when = load_draft(conn, FORM_KEY, order_id=int(order_id))
        return values if isinstance(values, dict) else {}
    rows = _rows(conn, order_id)
    key = _resolve(rows, _finals_if_needed(conn, order_id, rows), fid)
    values = rows.get(key) if key else None
    return dict(values) if isinstance(values, dict) else {}


def _title(values: dict) -> str:
    return " ".join(x for x in (values.get("customer"), values.get("project_name")) if x) or "待录入单"


def _load_key(conn: sqlite3.Connection, order_id, key: str) -> dict:
    from bll.forms import load_draft

    values, _when = load_draft(conn, key, order_id=int(order_id))
    return values if isinstance(values, dict) else {}


def set_erp_state(conn: sqlite3.Connection, order_id, state: dict, *, file_id=None) -> None:
    """程序直连 ERP 录到哪一步了（2026-11-17，`bll/erp_api/order_push`）：JX 号一拿到就记进 `erp_state`
    （{djno, djid, step}），中途断了再录是接着录同一张。状态记成 filled（2026-12-08 之前插件侧栏也认这个状态，
    不新造状态）。`file_id`：记在那一份已制合同的那一行（2026-12-12）。"""
    from bll.forms import save_draft

    key = _key_for(conn, order_id, file_id)
    values = _load_key(conn, order_id, key)
    if not values:
        raise ValueError("这一单没有待录入单。")
    if values.get("status") == "done":
        raise ValueError(f"这一单已经录进 ERP 了（{values.get('order_no') or ''}）。")
    values["status"] = "filled"
    values["erp_state"] = dict(state or {})
    values["entering_by"] = _actor()
    values["entering_at"] = clock.now_str()
    save_draft(conn, key, values, order_id=int(order_id), title=_title(values))


def mark_done(conn: sqlite3.Connection, order_id, order_no: str, erp: dict | None = None, *, file_id=None) -> str:
    """录成、回读对上之后：把 ERP 出的 JX 号写回这一单，待录入单记成 done。返回一句结果。
    这一单还没有订单号：照 `order_ops.fill_order_no` 填成订单号（同插件那条口径）；已经有了（这个文件夹里别的已制合同录过，
    2026-12-12）：照 `order_ops.add_order_no` 另记在这个文件夹上。号写不回去（号在别的单上）照实说，待录入单照样记 done
    （ERP 里确实有这张单了）。"""
    from bll.forms import save_draft
    from bll.store.order_ops import add_order_no, fill_order_no, order_no_of

    key = _key_for(conn, order_id, file_id)
    values = _load_key(conn, order_id, key)
    have = order_no_of(conn, int(order_id))
    if not have:
        filled = fill_order_no(conn, int(order_id), order_no, note="明言大脑直连 ERP 录入")
        back = (f"订单号 {order_no} 已写回这一单。" if filled
                else f"订单号 {order_no} 没写回这一单：这一单已经有号，或这个号在别的单上。")
    elif _norm(order_no) == have:
        back = f"订单号 {order_no} 已写回这一单。"
    else:
        got = add_order_no(conn, int(order_id), order_no, note="明言大脑直连 ERP 录入（这个文件夹里的另一份已制合同）")
        back = (f"订单号 {order_no} 也记在这一单上。" if got
                else f"订单号 {order_no} 没记上这一单：这个号在别的单上。")
    values.update({"status": "done", "order_no": order_no, "done_by": _actor(), "done_at": clock.now_str(),
                   "erp": dict(erp or {})})
    fid = _fid(file_id)
    if fid is not None:
        values["final_id"] = fid
    save_draft(conn, key, values, order_id=int(order_id), title=_title(values))   # save_draft 会提交
    return back


def note_tasks(conn: sqlite3.Connection, order_id, tasks: list, *, file_id=None) -> None:
    """ERP 审到生效之后生成的生产任务单（JX….1、JX….2，`approve.tasks_of`）记进这一单录完的那一份（`erp.tasks`）。
    分几单录的（2026-12-07 第 2 条）每一单审到生效各交一批：按任务单号并进去（同一个号后来的替掉先前的），不盖掉别的单的。
    状态不动；这一单没有待录入单、还没录完就不记。`file_id`：记在那一份已制合同的那一行（2026-12-12）。"""
    from bll.forms import save_draft

    key = _key_for(conn, order_id, file_id)
    values = _load_key(conn, order_id, key)
    if not values or values.get("status") != "done":
        return
    erp = dict(values.get("erp") or {})
    merged = {_s(t.get("djno")): dict(t) for t in erp.get("tasks") or [] if isinstance(t, dict)}
    merged.update({_s(t.get("djno")): dict(t) for t in tasks or [] if isinstance(t, dict)})
    erp["tasks"] = list(merged.values())
    values["erp"] = erp
    save_draft(conn, key, values, order_id=int(order_id), title=_title(values))


def note_approval(conn: sqlite3.Connection, order_id, approval: dict, *, djno: str = "", file_id=None) -> None:
    """审核那一步走到哪儿记进录完的那一份（`erp.approved` / `erp.placed`，2026-12-04 复核）：没审完（ERP 拦了、有提醒人没点
    「照样审核」、出错）的，下次点「录进 ERP」问要不要接着审——原先录完就记 done，审核没成之后哪儿都审不了，逐片要加的工序
    （记在 `erp.routes`）也就丢了。分几单录的（`erp.parts`）记在 `djno` 那一张上，最外层的 `approved` 是几张都审到了没有。
    这一单没录完不记。`file_id`：记在那一份已制合同的那一行（2026-12-12）。"""
    from bll.forms import save_draft

    key = _key_for(conn, order_id, file_id)
    values = _load_key(conn, order_id, key)
    if not values or values.get("status") != "done" or not isinstance(approval, dict):
        return
    erp = dict(values.get("erp") or {})
    parts = [dict(p) for p in erp.get("parts") or [] if isinstance(p, dict)]
    no = _s(djno)
    hit = next((p for p in parts if _s(p.get("djno")) == no), None) if no else None
    if hit is not None:
        hit["approved"] = bool(approval.get("done"))
        hit["placed"] = str(approval.get("placed") or "")
        erp["parts"] = parts
        erp["approved"] = all(p.get("approved") is True for p in parts)
        erp["placed"] = _s(parts[0].get("placed"))
    else:
        erp["approved"] = bool(approval.get("done"))
        erp["placed"] = str(approval.get("placed") or "")
    values["erp"] = erp
    save_draft(conn, key, values, order_id=int(order_id), title=_title(values))


def approval_pending(values: dict | None) -> dict:
    """录完了、审核没走完的那一份的 `erp` 段（{djno, routes, approve_until, placed…}），`pending` 是还没审完的那几张 JX 号
    （分几单录的照先后：审过一张起，没审到的都算；`djno` 是其中第一张）；不是这种回 {}。
    老的（2026-12-04 之前录完的，没记过审没审完）不算。"""
    values = values or {}
    erp = values.get("erp") if isinstance(values.get("erp"), dict) else {}
    if values.get("status") != "done":
        return {}
    parts = [p for p in erp.get("parts") or [] if isinstance(p, dict) and _s(p.get("djno"))]
    if parts:
        if not any("approved" in p for p in parts):
            return {}
        pending = [_s(p["djno"]) for p in parts if p.get("approved") is not True]
        return {**erp, "pending": pending, "djno": pending[0]} if pending else {}
    if erp.get("approved") is False and str(erp.get("djno") or "").strip():
        return {**erp, "pending": [str(erp["djno"]).strip()]}
    return {}


# ---------------------------------------------------------------- ERP 里删掉了的（2026-12-13）

#: 记账里每一单自己的那几格（同 `order_push._PART_KEYS`；ERP 里那一张不在了，最外层这几格跟着拿掉）
_PART_KEYS = ("djno", "djid", "step", "ctno", "fees", "routes", "reissued")
#: 录完 / 录到一半那几格：这一份录过的单在 ERP 里全没了，退回「待录入」时一并拿掉
_ENTERED_KEYS = ("erp", "erp_state", "order_no", "done_by", "done_at", "entering_by", "entering_at")


def recorded_orders(values: dict | None) -> list[dict]:
    """这一行记着 ERP 里有的那几张单 [{djno, djid, ctno}]（号折过、去重；`bll/erp_api/gone.py` 拿去核还在不在）。
    录完的照 `erp`（分几单录的照 `erp.parts`），录到一半的照 `erp_state`（最外层与每一单的 `parts`）。没有回 []。"""
    values = values if isinstance(values, dict) else {}
    found: list[dict] = []
    if _s(values.get("status")) == "done":
        erp = values.get("erp") if isinstance(values.get("erp"), dict) else {}
        parts = [p for p in erp.get("parts") or [] if isinstance(p, dict) and _s(p.get("djno"))]
        found = parts or [{"djno": values.get("order_no") or erp.get("djno"), "djid": erp.get("djid"),
                           "ctno": erp.get("ctno")}]
    else:
        state = values.get("erp_state") if isinstance(values.get("erp_state"), dict) else {}
        parts = state.get("parts")
        parts = list(parts.values()) if isinstance(parts, dict) else list(parts or [])
        found = [state] + [p for p in parts if isinstance(p, dict)]
    out: list[dict] = []
    for rec in found:
        no = _norm(rec.get("djno"))
        if not no or any(o["djno"] == no for o in out):
            continue
        try:
            djid = int(rec.get("djid") or 0)
        except (TypeError, ValueError):
            djid = 0
        out.append({"djno": no, "djid": djid, "ctno": _s(rec.get("ctno") or values.get("ctno"))})
    return out


def numbered_rows(conn: sqlite3.Connection, order_id) -> dict:
    """这一单记着 ERP 单号的那几行待录入单 {form_key: 值}（录完的、录到一半的）。"""
    return {k: v for k, v in _rows(conn, order_id).items() if recorded_orders(v)}


def forget_numbers(conn: sqlite3.Connection, order_id, key: str, numbers) -> list[str]:
    """ERP 里已经没有了的那几张单（删了，或号被 ERP 重新发给了别的单）从这一行里拿掉，回拿掉了哪几个号（折过）；
    这一行里没有它们回 []、什么都不写。提交。

    - 这一行录过的单全没了：退回「待录入」（`status = pending`），下次「录进 ERP」照新单录；录完的那一份录完那几格拿掉，
      录到一半的只拿掉每一单自己的那几格（几单共用的新建客户、销售合同留着，接着录不另建）；
    - 分几单录的只没了几张：那几张从 `erp.parts`（录到一半的是 `erp_state.parts` 与最外层）里拿掉，剩下的照旧；
      录完的那一份订单号换成剩下的第一张，ERP 生成的生产任务单（`erp.tasks`）里属于没了的那几张的一并拿掉；
    - 拿掉了什么记在 `erp_gone`（[{numbers, at, by}]，只增）。文件夹上的订单号由调用方照这一份拿（`bll/erp_api/gone.py`）。"""
    from bll.forms import save_draft

    values = _load_key(conn, order_id, key)
    gone = {_norm(n) for n in numbers or () if _norm(n)}
    hit = [n for n in entry_numbers(values) if n in gone]
    if not hit:
        return []
    if _s(values.get("status")) == "done":
        erp = dict(values.get("erp") or {})
        parts = [dict(p) for p in erp.get("parts") or [] if isinstance(p, dict) and _s(p.get("djno"))]
        left = [p for p in parts if _norm(p.get("djno")) not in gone]
        if parts and left:
            erp["parts"] = left
            erp["djno"], erp["djid"] = left[0].get("djno"), left[0].get("djid")
            if any("approved" in p for p in left):
                erp["approved"] = all(p.get("approved") is True for p in left)
            erp["tasks"] = [t for t in erp.get("tasks") or []
                            if isinstance(t, dict) and _norm(t.get("djno")) not in gone]
            values["erp"], values["order_no"] = erp, _s(left[0].get("djno"))
        else:
            _back_to_pending(values)
    else:
        state = dict(values.get("erp_state") or {})
        parts = state.get("parts")
        if isinstance(parts, dict):
            state["parts"] = {k: v for k, v in parts.items()
                              if not (isinstance(v, dict) and _norm(v.get("djno")) in gone)}
        if _norm(state.get("djno")) in gone:
            for k in _PART_KEYS:
                state.pop(k, None)
        values["erp_state"] = state
        if not recorded_orders(values):
            # 录到一半的那几张全没了：退回「待录入」；几单共用的那几格（上一次新建的客户、销售合同…）留在记账里，
            # 接着录时照旧认得出、不另建一份
            values["status"] = "pending"
            for k in ("entering_by", "entering_at"):
                values.pop(k, None)
    values["erp_gone"] = [*(g for g in values.get("erp_gone") or [] if isinstance(g, dict)),
                          {"numbers": hit, "at": clock.now_str(), "by": _actor()}]
    save_draft(conn, key, values, order_id=int(order_id), title=_title(values))   # save_draft 会提交
    return hit


def _back_to_pending(values: dict) -> None:
    for k in _ENTERED_KEYS:
        values.pop(k, None)
    values["status"] = "pending"


def status_of(conn: sqlite3.Connection, order_id, *, file_id=None) -> str:
    """这一单（给了 `file_id` 是那一份已制合同）的待录入单处在哪一步（pending / filled / done），没有是空串。"""
    if order_id is None:
        return ""
    return _s(load(conn, order_id, file_id=file_id).get("status"))


def list_entries(conn: sqlite3.Connection, statuses=("pending", "filled")) -> list[dict]:
    """库里的待录入单（给对话工具 / 自检看）：老那一行与一份已制合同一行的那几行都列，`file_id` 是哪一份已制合同的
    （老那一行没记 `final_id` 的是 None），`file_ids` 是这一张录的那几份（几份合成一张录的几份都在，2026-12-14）。
    坏 JSON 的当 pending 摆出来。"""
    rows = conn.execute("SELECT id, form_key, order_id, title, values_json, updated_at FROM form_drafts"
                        " WHERE form_key = ? OR SUBSTR(form_key, 1, 10) = ?"
                        " ORDER BY updated_at DESC, id DESC", (FORM_KEY, FILE_KEY_PREFIX)).fetchall()
    out = []
    for row in rows:
        row = dict(row)
        try:
            values = json.loads(row.get("values_json") or "{}")
        except ValueError:
            values = {}
        values = values if isinstance(values, dict) else {}
        status = _s(values.get("status")) or "pending"
        if statuses and status not in statuses:
            continue
        key = str(row.get("form_key") or "")
        fid = _fid(values.get("final_id")) if key == FORM_KEY else _key_file(key)
        out.append({"id": int(row["id"]), "order_id": row.get("order_id"), "title": _s(row.get("title")),
                    "status": status, "status_zh": STATUS_ZH.get(status, status), "draft": values,
                    "file_id": fid, "file_ids": members_of(values) or ([fid] if fid is not None else []),
                    "updated_at": _s(row.get("updated_at"))})
    return out
