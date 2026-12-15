"""助手自己跑（2026-12-15，agent 层）：人建的助手挂在定时或「有新文件进来」上，到点自己开一个对话干活。

由来：用户 2026-12-15「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent……现在系统性构建一套"agent创建"的
0学习成本的模式」，问「建好的助手怎么开始干活」时选了「还要能自己跑」（挂在事件上自动跑，比如文件放进某个文件夹、每天定时）。

一个触发是什么
--------------
`Trigger`：谁的（`owner` = 登录名）、哪个助手（`mode_key` = custom:<编号>）、怎么触发——
- `daily`：每天 `at`（HH:MM，北京时间）；
- `weekly`：每周 `weekdays`（1 = 周一 … 7 = 周日）的 `at`；
- `files`：订单文件夹里有新文件进来（可限 `customer` 客户名里含的字、`doc_kind` 单据类型码），攒到
  `files_settle_s` 秒没有更新的再跑一次，新文件当这一轮「刚放进来的文件」交给它。限了单据类型的，**没分类的也交**
  （`UNSORTED`）：进库时的类型只按文件名认，客户的料单叫什么的都有，大半落成未分类；只认写明了的，真料单进来不跑，
  看过的又不再看（2026-12-15 真跑：《…下单表.xlsx》进了单，「有新料单就跑」的助手没动）。开头那句让它先看是不是这一种。
一人一个助手一个触发；公司共享的助手谁开谁的（存在开的人名下，跑的时候用他的身份与权限）。

存哪
----
`form_drafts` 一个触发一行：`form_key = "agent-run:<随机串>"`、`order_id` 空、`title` = 助手名、`values_json` = 整个触发。
零 DDL，老版本看不见（同 `chat-mode:` / `agent-task:` 的办法；前缀不许有下划线——MySQL 的 LIKE 当通配）。

口径（别退回去）
----------------
- **只在这台电脑开着、本人登录着时跑**（壳层 `activity/agent_autorun.AutorunScheduler` 起；测试与自检不起）。关着机错过的定时，
  开机后在 `catchup_hours` 小时之内补跑一次（只补最近那一次，不一次补一串），超过就等下一次。
- **抢着跑只跑一份**：同一个人开着两台电脑，`claim` 用 `UPDATE … WHERE values_json = 旧的那一份` 抢（比时间戳稳：同一秒里两台
  都写，时间戳一样，整份文字不会一样——里面有 `rev`）。抢不到的那台重读、不跑。
- 每个触发每天最多跑 `max_runs_per_day` 次（花的是模型的钱），到了就停到明天。
- 「有新文件」第一次设上时从当时库里最大的文件编号往后算，**不翻旧账**；只认这个人看得见的单（`bll/auth/limits.orders_where`），
  不挂在订单上的文件不算。
- 跑的那一轮是**没人看着的**（`ChatService.run_turn(unattended=True)`）：头一句是程序写的，`user_said` 恒不认（不是人说的）；
  界面动作、启用卡、选项卡不做；要人确认的写操作**一项都不在后台做**——跑到那一步就停，整轮挂起存进这个对话的任务
  （`ChatService.park`），人打开那个对话时照原样摆确认卡，点了接着跑（同对话里的确认卡回程）。只读的、只新增一条 / 只产一份文件的照做。
- 跑完说结果的那一句由程序照这一轮的事件拼（`summary`），不问模型；壳层把它记成一条待办 + 底栏一句。

纯 bll、只用标准库；连接由调用方给。
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

#: `form_drafts.form_key` 的前缀（见文件头：不许有下划线）
FORM_PREFIX = "agent-run:"
KIND_DAILY = "daily"
KIND_WEEKLY = "weekly"
KIND_FILES = "files"
KINDS = (KIND_DAILY, KIND_WEEKLY, KIND_FILES)
#: 这个对话的任务那一种（`bll/agent/tasks`）：记着是哪个触发跑出来的、挂起的那一轮
TASK_KIND = "autorun"

#: `config/ai_routing.yaml` 的 `agent.autorun` 段，代码层同缺省（铁律 4：升级上来的机器那份 yaml 没有这一段）
DEFAULTS = {"enabled": True, "poll_minutes": 5, "files_settle_s": 120, "max_runs_per_day": 12, "catchup_hours": 12,
            "max_files": 20}
_BOUNDS = {"poll_minutes": (1, 60), "files_settle_s": (10, 3600), "max_runs_per_day": (1, 200),
           "catchup_hours": (0, 72), "max_files": (1, 100)}
WEEKDAY_ZH = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日"}
_ZH_WEEKDAY = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7, "七": 7}


def settings() -> dict:
    """`ai_routing.yaml` 的 `agent.autorun`，缺的格按 `DEFAULTS`；写坏了的格也按缺省。`enabled` 只认写明了关的。"""
    out = dict(DEFAULTS)
    try:
        from bll.config import load_ai_routing_config

        raw = ((load_ai_routing_config() or {}).get("agent") or {}).get("autorun") or {}
    except Exception:  # noqa: BLE001 - 配置读不出就按缺省
        raw = {}
    if not isinstance(raw, dict):
        return out
    value = raw.get("enabled", True)
    out["enabled"] = not (value is False or str(value).strip().lower() in ("false", "no", "off", "0", "关"))
    for key, (lo, hi) in _BOUNDS.items():
        try:
            out[key] = max(lo, min(hi, int(raw.get(key, out[key]))))
        except (TypeError, ValueError):
            pass
    return out


# ---------------------------------------------------------------- 谁能用

def who() -> str:
    from bll.knowledge.sources import current_owner_name

    return current_owner_name()


def allowed() -> bool:
    """这个人能不能让助手自己跑：开关开着、登录着、不是外协人员、岗位用得了「助手自己跑」（`chat.autorun`）。判不出按不能。"""
    try:
        from bll.auth import features, limits

        return bool(settings()["enabled"] and who() and not limits.is_outsourcer()
                    and features.allowed("chat.modes") and features.allowed("chat.autorun"))
    except Exception:  # noqa: BLE001
        return False


def refusal() -> str:
    """不能让助手自己跑时那一句（结果，不指路）；能回空串。"""
    if allowed():
        return ""
    try:
        from bll.auth import features

        if not settings()["enabled"]:
            return "这台电脑上助手自己跑是关着的。"
        if not who():
            return "没登录，助手不能自己跑。"
        for key in ("chat.modes", "chat.autorun"):
            if not features.allowed(key):
                return features.hidden_said(key) + "。"
    except Exception:  # noqa: BLE001
        pass
    return "这个账号不能让助手自己跑。"


# ---------------------------------------------------------------- 一个触发

@dataclass
class Trigger:
    owner: str
    mode_key: str
    name: str = ""
    kind: str = KIND_DAILY
    at: str = "08:00"
    weekdays: tuple = ()
    customer: str = ""
    doc_kind: str = ""
    enabled: bool = True
    #: 「有新文件」看到哪个文件编号了（这一份之后的才算新的）
    last_file_id: int = 0
    #: 定时最近跑过的那一次（`YYYY-MM-DD HH:MM`）
    last_slot: str = ""
    #: 每天跑了几次：{YYYY-MM-DD: 次数}（只留最近几天）
    runs: dict = field(default_factory=dict)
    last_run_at: str = ""
    last_session_id: int | None = None
    #: 设上（或改了）的时刻：在这之前的定时不补
    set_at: str = ""
    #: 每存一次加一（抢着跑时整份文字比，见文件头）
    rev: int = 0
    db_id: int | None = None
    #: 读出来时那一行的 values_json 原文（`claim` 拿它比）
    raw: str = ""

    def to_dict(self) -> dict:
        return {"owner": self.owner, "mode_key": self.mode_key, "name": self.name, "kind": self.kind, "at": self.at,
                "weekdays": list(self.weekdays), "customer": self.customer, "doc_kind": self.doc_kind,
                "enabled": bool(self.enabled), "last_file_id": int(self.last_file_id or 0), "last_slot": self.last_slot,
                "runs": dict(self.runs), "last_run_at": self.last_run_at, "last_session_id": self.last_session_id,
                "set_at": self.set_at, "rev": int(self.rev or 0)}

    def describe(self) -> str:
        """怎么触发，一句人话（「每天 08:00」「每周一、三 08:00」「有新文件进来（客户含「信义」、料单）」）。"""
        if self.kind == KIND_DAILY:
            return f"每天 {self.at}"
        if self.kind == KIND_WEEKLY:
            days = "、".join(WEEKDAY_ZH.get(int(d), "") for d in self.weekdays if int(d) in WEEKDAY_ZH)
            return f"每周{days} {self.at}"
        bits = []
        if self.customer:
            bits.append(f"客户含「{self.customer}」")
        if self.doc_kind:
            from bll.store.customer_overview import doc_kind_zh

            bits.append(doc_kind_zh(self.doc_kind))
        return "有新文件进来" + (f"（{'、'.join(bits)}）" if bits else "")


def _from_row(row) -> Trigger | None:
    try:
        raw = str(row["values_json"] or "{}")
        data = json.loads(raw)
    except (TypeError, ValueError, KeyError):
        return None
    if not isinstance(data, dict) or not data.get("mode_key") or data.get("kind") not in KINDS:
        return None
    try:
        days = tuple(int(d) for d in data.get("weekdays") or () if 1 <= int(d) <= 7)
    except (TypeError, ValueError):
        days = ()
    runs = data.get("runs") if isinstance(data.get("runs"), dict) else {}
    try:
        sid = int(data["last_session_id"]) if data.get("last_session_id") else None
    except (TypeError, ValueError):
        sid = None
    try:
        last_file = int(data.get("last_file_id") or 0)
        rev = int(data.get("rev") or 0)
    except (TypeError, ValueError):
        last_file, rev = 0, 0
    return Trigger(owner=str(data.get("owner") or ""), mode_key=str(data["mode_key"]),
                   name=str(data.get("name") or row["title"] or ""), kind=str(data["kind"]),
                   at=str(data.get("at") or "08:00"), weekdays=days, customer=str(data.get("customer") or ""),
                   doc_kind=str(data.get("doc_kind") or ""), enabled=bool(data.get("enabled", True)),
                   last_file_id=last_file, last_slot=str(data.get("last_slot") or ""),
                   runs={str(k): int(v) for k, v in runs.items() if str(v).isdigit()},
                   last_run_at=str(data.get("last_run_at") or ""), last_session_id=sid,
                   set_at=str(data.get("set_at") or ""), rev=rev, db_id=int(row["id"]), raw=raw)


def _rows(conn) -> list:
    return conn.execute("SELECT id, title, values_json FROM form_drafts WHERE form_key LIKE ? AND order_id IS NULL"
                        " ORDER BY id", (FORM_PREFIX + "%",)).fetchall()


def load_mine(conn, owner: str | None = None) -> list[Trigger]:
    """这个人设的全部触发（关着的也在）。"""
    me = who() if owner is None else owner
    if not me:
        return []
    return [t for t in (_from_row(r) for r in _rows(conn)) if t is not None and t.owner == me]


def find(conn, mode_key: str, owner: str | None = None) -> Trigger | None:
    """这个人给这个助手设的那一个；没有回 None。"""
    return next((t for t in load_mine(conn, owner) if t.mode_key == str(mode_key or "")), None)


def reload(conn, trigger: Trigger) -> Trigger | None:
    """按编号重读一遍（抢输了、别的电脑改过之后）。"""
    if trigger.db_id is None:
        return None
    row = conn.execute("SELECT id, title, values_json FROM form_drafts WHERE id = ? AND form_key LIKE ?",
                       (int(trigger.db_id), FORM_PREFIX + "%")).fetchone()
    return _from_row(row) if row is not None else None


# ---------------------------------------------------------------- 参数

def parse_at(text) -> str:
    """「8:00」「08:30」「8点」「8点半」「20：15」→ HH:MM；认不出回空串。"""
    s = str(text or "").strip().replace("：", ":")
    m = re.fullmatch(r"(\d{1,2})(?::(\d{1,2})|点(半|(\d{1,2})分?)?)?", s)
    if not m:
        return ""
    hour = int(m.group(1))
    if m.group(2) is not None:
        minute = int(m.group(2))
    elif m.group(3) == "半":
        minute = 30
    elif m.group(4) is not None:
        minute = int(m.group(4))
    else:
        minute = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return ""
    return f"{hour:02d}:{minute:02d}"


def parse_weekdays(raw) -> tuple:
    """1～7 的数、或「一」「三」「周五」「星期日」这种 → 去重排好的 (1..7)。认不出的那一个不要。"""
    items = raw if isinstance(raw, (list, tuple)) else re.split(r"[、,，\s]+", str(raw or ""))
    out: set[int] = set()
    for item in items:
        if isinstance(item, int) and not isinstance(item, bool):
            if 1 <= item <= 7:
                out.add(item)
            continue
        s = str(item or "").strip().replace("星期", "").replace("周", "").replace("礼拜", "")
        if s.isdigit() and 1 <= int(s) <= 7:
            out.add(int(s))
        elif s in _ZH_WEEKDAY:
            out.add(_ZH_WEEKDAY[s])
    return tuple(sorted(out))


def check(kind, at="", weekdays=(), doc_kind="") -> tuple[dict | None, str]:
    """一个触发的参数认不认得：认得回 (规整过的几格, "")，认不得回 (None, 为什么)。"""
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        return None, "没说清怎么自己跑（每天、每周几、还是有新文件进来）。"
    out: dict = {"kind": kind, "at": "", "weekdays": (), "doc_kind": ""}
    if kind in (KIND_DAILY, KIND_WEEKLY):
        out["at"] = parse_at(at)
        if not out["at"]:
            return None, "几点跑没说清。"
    if kind == KIND_WEEKLY:
        out["weekdays"] = parse_weekdays(weekdays)
        if not out["weekdays"]:
            return None, "每周哪几天跑没说清。"
    code = str(doc_kind or "").strip()
    if code:
        from bll.store.customer_overview import DOC_KIND_ZH

        if code not in DOC_KIND_ZH:
            code = next((c for c, zh in DOC_KIND_ZH.items() if zh == code), "")
        if not code:
            return None, f"没有「{doc_kind}」这种单据类型。"
        out["doc_kind"] = code
    return out, ""


def max_file_id(conn) -> int:
    row = conn.execute("SELECT MAX(id) FROM files").fetchone()
    try:
        return int(row[0] or 0) if row is not None else 0
    except (TypeError, ValueError, IndexError):
        return 0


# ---------------------------------------------------------------- 写

def _write(conn, trigger: Trigger, *, expect: str | None = None) -> bool:
    """存一个触发（没有就插）。`expect` 给了 = 只在库里那一份还是它时才改（抢着跑用）；改上了回 True。自己提交。"""
    from bll import clock

    trigger.rev = int(trigger.rev or 0) + 1
    payload = json.dumps(trigger.to_dict(), ensure_ascii=False)
    now = clock.now_str()
    if trigger.db_id is None:
        cur = conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                           (FORM_PREFIX + uuid.uuid4().hex[:16], None, trigger.name, payload, now))
        trigger.db_id = int(cur.lastrowid)
        conn.commit()
        trigger.raw = payload
        return True
    if expect is None:
        conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ? AND form_key LIKE ?",
                     (trigger.name, payload, now, int(trigger.db_id), FORM_PREFIX + "%"))
        conn.commit()
        trigger.raw = payload
        return True
    cur = conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ? AND values_json = ?",
                       (trigger.name, payload, now, int(trigger.db_id), expect))
    won = bool(int(cur.rowcount or 0))
    conn.commit()
    if won:
        trigger.raw = payload
    return won


def set_trigger(conn, *, mode_key: str, name: str, kind, at="", weekdays=(), customer="", doc_kind="",
                owner: str | None = None) -> tuple[bool, str, Trigger | None]:
    """给这个人的这个助手设上（或改成）一个触发。回 (成没成, 那一句, 触发)。权限与助手在不在由调用方先核。"""
    from bll import clock

    me = who() if owner is None else owner
    if not me:
        return False, "没登录，助手不能自己跑。", None
    got, why = check(kind, at, weekdays, doc_kind)
    if got is None:
        return False, why + "没设上。", None
    old = find(conn, mode_key, me)
    trig = old or Trigger(owner=me, mode_key=str(mode_key))
    was_files = old is not None and old.kind == KIND_FILES and old.enabled
    trig.name = str(name or trig.name or "")
    trig.kind, trig.at, trig.weekdays, trig.doc_kind = got["kind"], got["at"], got["weekdays"], got["doc_kind"]
    trig.customer = " ".join(str(customer or "").split())[:40]
    trig.enabled = True
    trig.set_at = clock.now().strftime("%Y-%m-%d %H:%M")
    if trig.kind == KIND_FILES and not was_files:
        trig.last_file_id = max_file_id(conn)          # 不翻旧账：从此刻库里最大的那一份往后算
    try:
        _write(conn, trig)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        from bll import errtext

        return False, f"「{trig.name}」自己跑没设上：{errtext.said(exc)}", None
    return True, f"「{trig.name}」设好了：{trig.describe()}自己跑。", trig


def turn_off(conn, mode_key: str, owner: str | None = None) -> tuple[bool, str]:
    """关掉这个人给这个助手设的触发（那一行留着，记着跑过几次）。"""
    trig = find(conn, mode_key, owner)
    if trig is None or not trig.enabled:
        return True, "它本来就没有自己跑。"
    trig.enabled = False
    try:
        _write(conn, trig)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        from bll import errtext

        return False, f"「{trig.name}」自己跑没关上：{errtext.said(exc)}"
    return True, f"「{trig.name}」不再自己跑了。"


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 到没到点

def _slot_text(when: datetime) -> str:
    return when.strftime("%Y-%m-%d %H:%M")


def _parse_slot(text: str) -> datetime | None:
    try:
        return datetime.strptime(str(text or ""), "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def latest_slot(trigger: Trigger, now: datetime) -> datetime | None:
    """`now` 之前（含）最近的那一次定时；不是定时的回 None。"""
    if trigger.kind not in (KIND_DAILY, KIND_WEEKLY):
        return None
    try:
        hour, minute = (int(x) for x in trigger.at.split(":"))
    except ValueError:
        return None
    for back in range(0, 8):
        day = (now - timedelta(days=back)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day > now:
            continue
        if trigger.kind == KIND_WEEKLY and day.isoweekday() not in trigger.weekdays:
            continue
        return day
    return None


def next_slot(trigger: Trigger, now: datetime) -> datetime | None:
    """`now` 之后最近的那一次定时（壳层的计时器对准它）。"""
    if trigger.kind not in (KIND_DAILY, KIND_WEEKLY) or not trigger.enabled:
        return None
    try:
        hour, minute = (int(x) for x in trigger.at.split(":"))
    except ValueError:
        return None
    for ahead in range(0, 8):
        day = (now + timedelta(days=ahead)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day <= now:
            continue
        if trigger.kind == KIND_WEEKLY and day.isoweekday() not in trigger.weekdays:
            continue
        return day
    return None


def due_slot(trigger: Trigger, now: datetime, conf: dict | None = None) -> str:
    """这一个定时此刻该不该跑：该跑回那一次（`YYYY-MM-DD HH:MM`），不该回空串。
    不跑的：关着的、不是定时的、那一次跑过了、那一次在设上之前、错过超过 `catchup_hours`、今天跑满了。"""
    conf = conf or settings()
    if not trigger.enabled:
        return ""
    slot = latest_slot(trigger, now)
    if slot is None:
        return ""
    text = _slot_text(slot)
    if trigger.last_slot and trigger.last_slot >= text:
        return ""
    set_at = _parse_slot(trigger.set_at)
    if set_at is not None and slot < set_at:
        return ""
    if now - slot > timedelta(hours=int(conf["catchup_hours"])):
        return ""
    if runs_today(trigger, now) >= int(conf["max_runs_per_day"]):
        return ""
    return text


def runs_today(trigger: Trigger, now: datetime) -> int:
    return int(trigger.runs.get(now.strftime("%Y-%m-%d"), 0))


# ---------------------------------------------------------------- 有没有新文件

#: 一次往后看多少个文件编号（筛掉的也算看过；看不完的下一次接着看）
_SCAN_ROWS = 200


#: 没分类的单据类型码（进库时按文件名认不出的）：限了单据类型的触发照样交给它，让它看内容定
UNSORTED = ("", "unknown")


def new_files(conn, trigger: Trigger, conf: dict | None = None) -> tuple[list[dict], int]:
    """`last_file_id` 之后进来的、挂在订单上的、这个人看得见的文件（按客户、单据类型筛）。
    回 ([{file_id, name, order_id, order_no, customer, doc_kind, created_at}]（编号从小到大，最多 `max_files` 份）,
    看到哪个编号了)——筛掉的也算看过，下一次从它往后找；攒满 `max_files` 份就停在最后那一份上，后面的下一次再跑。"""
    from bll.ai.tools import name_of
    from bll.auth import limits

    conf = conf or settings()
    where = ["f.id > ?", "f.order_id IS NOT NULL"]
    params: list = [int(trigger.last_file_id or 0)]
    if limits.filtering():
        seen = limits.orders_where("o")
        if seen:
            where.append(seen)
    if trigger.doc_kind:
        where.append("(f.doc_kind = ? OR f.doc_kind IS NULL" + " OR f.doc_kind = ?" * len(UNSORTED) + ")")
        params.extend((trigger.doc_kind, *UNSORTED))
    rows = conn.execute(
        "SELECT f.id, f.src_path, f.archive_path, f.oss_key, f.doc_kind, f.order_id, f.created_at, o.order_no,"
        " o.customer FROM files f JOIN orders o ON o.id = f.order_id WHERE " + " AND ".join(where)
        + " ORDER BY f.id LIMIT ?", (*params, _SCAN_ROWS)).fetchall()
    out: list[dict] = []
    upto = int(trigger.last_file_id or 0)
    want = "".join(str(trigger.customer or "").split())
    for r in rows:
        row = dict(r)
        upto = max(upto, int(row["id"]))
        if want and want not in "".join(str(row.get("customer") or "").split()):
            continue
        out.append({"file_id": int(row["id"]), "name": name_of(row) or "（无文件名）", "order_id": int(row["order_id"]),
                    "order_no": str(row.get("order_no") or ""), "customer": str(row.get("customer") or ""),
                    "doc_kind": str(row.get("doc_kind") or ""), "created_at": str(row.get("created_at") or "")})
        if len(out) >= int(conf["max_files"]):
            break
    return out, upto


def settle_left(files, now: datetime, conf: dict | None = None) -> float:
    """新文件还要再攒多少秒（最新那一份进来不到 `files_settle_s` 秒：人可能还在往里拖）；0 = 攒够了。
    进来的时刻认不出的当攒够了（宁可早跑一趟，不卡死在那儿）。库里的时间是北京时间，与 `bll.clock.now()` 同一个钟。"""
    conf = conf or settings()
    newest = None
    for f in files or ():
        text = str(f.get("created_at") or "")[:19]
        try:
            when = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        newest = when if newest is None or when > newest else newest
    if newest is None:
        return 0.0
    left = float(conf["files_settle_s"]) - (now - newest).total_seconds()
    return max(0.0, left)


# ---------------------------------------------------------------- 抢这一次

def claim(conn, trigger: Trigger, now: datetime, *, slot: str = "", upto: int = 0,
          conf: dict | None = None) -> Trigger | None:
    """抢这一次跑（定时给 `slot`，有新文件给 `upto` = 看到哪个文件编号）。抢到了回改好的触发，抢输了 / 今天跑满了回 None。"""
    conf = conf or settings()
    if not trigger.enabled or runs_today(trigger, now) >= int(conf["max_runs_per_day"]):
        return None
    expect = trigger.raw
    if not expect:
        return None
    today = now.strftime("%Y-%m-%d")
    keep = sorted(trigger.runs)[-6:]
    trigger.runs = {d: trigger.runs[d] for d in keep}
    trigger.runs[today] = trigger.runs.get(today, 0) + 1
    if slot:
        trigger.last_slot = slot
    if upto:
        trigger.last_file_id = max(int(trigger.last_file_id or 0), int(upto))
    trigger.last_run_at = _slot_text(now)
    try:
        return trigger if _write(conn, trigger, expect=expect) else None
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        print(f"[autorun] 抢「{trigger.name}」这一次没成: {exc!r}", file=sys.stderr, flush=True)
        return None


def skip_files(conn, trigger: Trigger, upto: int) -> None:
    """新进来的文件全被筛掉了：只把「看到哪儿了」往后挪（抢不到就算了，下一次照样会筛掉）。不算一次跑。"""
    expect = trigger.raw
    trigger.last_file_id = max(int(trigger.last_file_id or 0), int(upto))
    try:
        _write(conn, trigger, expect=expect)
    except Exception:  # noqa: BLE001
        _rollback(conn)


def record_session(conn, trigger: Trigger, session_id: int) -> None:
    """这一次跑出的那个对话记在触发上（不抢：别的电脑这期间改了就不记，只是少一格）。"""
    expect = trigger.raw
    trigger.last_session_id = int(session_id)
    try:
        _write(conn, trigger, expect=expect)
    except Exception:  # noqa: BLE001
        _rollback(conn)


# ---------------------------------------------------------------- 跑一次

#: 这个进程里正在自己跑的对话（对话页往里发话之前问 `is_running`：两轮同时写一个对话会搅在一起）
_RUNNING: set = set()


def is_running(session_id) -> bool:
    try:
        return int(session_id) in _RUNNING
    except (TypeError, ValueError):
        return False


def opening(trigger: Trigger, *, slot: str = "", files=()) -> str:
    """这一轮的头一句（程序写的，模型知道不是人说的）。"""
    if trigger.kind == KIND_FILES:
        files = list(files or ())
        orders = []
        for f in files:
            label = f.get("order_no") or f"订单 id {f.get('order_id')}"
            if f.get("customer"):
                label = f"{f['customer']} · {label}"
            if label not in orders:
                orders.append(label)
        names = "、".join(f"《{f.get('name')}》（编号 {f.get('file_id')}）" for f in files[:10])
        more = f"等 {len(files)} 份" if len(files) > 10 else f"共 {len(files)} 份"
        unsorted = ""
        if trigger.doc_kind:
            loose = [f for f in files if str(f.get("doc_kind") or "") in UNSORTED]
            if loose:
                from bll.store.customer_overview import doc_kind_zh

                kind = doc_kind_zh(trigger.doc_kind)
                unsorted = (f"其中 {len(loose)} 份还没分类，先看是不是{kind}，不是就不做。" if len(loose) < len(files)
                            else f"这几份还没分类，先看是不是{kind}，不是就不做。")
        return (f"自动运行：{'；'.join(orders[:5])} 进了新文件 {names}，{more}。{unsorted}照你的做法把这几份处理了；"
                "要我确认的写操作会摆成确认卡，等我回来定。")
    return (f"自动运行：{trigger.describe()}（这一次是 {slot}）。照你的做法把今天这一趟做了；"
            "要我确认的写操作会摆成确认卡，等我回来定。")


def session_title(trigger: Trigger, now: datetime) -> str:
    """跑出来的那个对话叫什么（列表里前面本来就摆着助手的名字）：「12月15日 08:00 自动」。"""
    return f"{now.month}月{now.day}日 {now.strftime('%H:%M')} 自动"


@dataclass
class RunResult:
    session_id: int | None = None
    name: str = ""
    #: 跑出来的那个对话叫什么、是哪个助手的（壳层往对话列表里添一行用）
    title: str = ""
    mode_key: str = ""
    #: 这一轮做出来几份文件
    files_out: int = 0
    #: 停下来等人确认的有几项（0 = 没停）
    waiting: int = 0
    error: str = ""
    final: str = ""


def run_once(service, trigger: Trigger, *, slot: str = "", files=(), now: datetime | None = None) -> RunResult:
    """跑一次（工作线程上调）：开一个这个助手的新对话、记一件 `autorun` 任务、照没人看着的那一种跑一轮；
    停在确认卡上就把整轮挂起存下（`service.park`）。永不抛：出错写在 `RunResult.error`。"""
    from bll import clock, errtext

    now = now or clock.now()
    out = RunResult(name=trigger.name, title=session_title(trigger, now), mode_key=trigger.mode_key)
    files = [dict(f) for f in (files or ())]
    events: dict = {"files": 0, "error": "", "final": ""}

    def on_event(kind, payload=None) -> None:
        if kind == "file_ready" and isinstance(payload, dict) and payload.get("file_id") is not None:
            events["files"] += 1
        elif kind == "error":
            events["error"] = str(payload or "")
        elif kind == "done":
            events["final"] = str(payload or "")

    sid = None
    try:
        sid = service.create_session(mode=trigger.mode_key)
        out.session_id = sid
        _RUNNING.add(int(sid))
        service.rename_session(sid, out.title)
        service.start_task(sid, TASK_KIND, title=trigger.name, goal=trigger.describe(),
                           state={"trigger": trigger.db_id, "slot": slot,
                                  "files": [int(f["file_id"]) for f in files]})
        text = opening(trigger, slot=slot, files=files)
        context = [{"file_id": f["file_id"], "name": f["name"]} for f in files]
        state = service.run_turn(sid, text, on_event, context_files=context, unattended=True)
        if state is not None:
            out.waiting = service.park(state)
    except Exception as exc:  # noqa: BLE001 - 一次没跑成只进结果与日志，不拦下一次
        print(f"[autorun] 「{trigger.name}」这一次没跑成: {exc!r}", file=sys.stderr, flush=True)
        out.error = errtext.said(exc)
    finally:
        if sid is not None:
            _RUNNING.discard(int(sid))
    out.files_out = int(events["files"])
    out.error = out.error or events["error"]
    out.final = events["final"]
    return out


def summary(result: RunResult) -> str:
    """跑完那一句（程序照这一轮的事件拼，记成待办、底栏摆）：只说结果。"""
    if result.session_id is None:
        return f"{result.name or '助手'}这一次没跑成：{result.error or '没开出对话'}"
    name = f"{result.name or '助手'}（{result.title}）" if result.title else (result.name or "助手")
    if result.error and not result.waiting:
        return f"{name}这一次没跑完：{result.error}"
    made = f"出了 {result.files_out} 份文件" if result.files_out else ""
    if result.waiting:
        return f"{name}停在 {result.waiting} 项改动上，等你确认" + (f"；{made}" if made else "") + "。"
    return f"{name}跑完了" + (f"：{made}" if made else "") + "。"


# ---------------------------------------------------------------- 看一遍

def _mode_gone(conn, trigger: Trigger) -> bool:
    """这个触发挂着的助手还在不在、这个人还看不看得见（删了、公司共享的收回了）。读不出当还在（下一次再看）。"""
    from bll.ai import work_modes

    db_id = work_modes.custom_id(trigger.mode_key)
    if db_id is None:
        return True
    mode = work_modes.find(conn, db_id)
    if mode is None:
        try:
            gone = not conn.execute("SELECT id FROM form_drafts WHERE id = ?", (int(db_id),)).fetchone()
        except Exception:  # noqa: BLE001
            return False
        return gone
    return bool(mode.owner and mode.owner != trigger.owner)


def sweep(make_service, *, now=None, should_stop=None, on_result=None) -> tuple[list[RunResult], float]:
    """把这个人设的触发看一遍（工作线程上调）：到点的定时、攒够了的新文件，一个个抢、一个个跑。
    回 (这一遍跑出来的结果, 最晚多少秒后再看一遍)。`make_service()` 每跑一次造一个新的 `ChatService`；
    `on_result(RunResult)` 每跑完一次就调（壳层记待办）。连不上库就停在那儿，等下一遍。永不抛。"""
    from bll import clock
    from bll.store import db

    conf = settings()
    wait = float(conf["poll_minutes"]) * 60
    results: list[RunResult] = []
    if not allowed():
        return results, wait
    stop = should_stop or (lambda: False)

    def soon(when: datetime | None, current: datetime) -> None:
        nonlocal wait
        if when is not None:
            wait = min(wait, max(1.0, (when - current).total_seconds() + 1))

    try:
        conn = db.connect()
        try:
            triggers = [t for t in load_mine(conn) if t.enabled]
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - 连不上库：这一遍不看
        print(f"[autorun] 读触发没成: {exc!r}", file=sys.stderr, flush=True)
        return results, wait
    for trigger in triggers:
        if stop():
            break
        current = now or clock.now()
        slot, files, upto, claimed = "", [], 0, None
        try:
            conn = db.connect()
            try:
                if _mode_gone(conn, trigger):
                    continue
                if trigger.kind == KIND_FILES:
                    files, upto = new_files(conn, trigger, conf)
                    if not files:
                        if upto > int(trigger.last_file_id or 0):
                            skip_files(conn, trigger, upto)
                        continue
                    left = settle_left(files, current, conf)
                    if left > 0:
                        soon(current + timedelta(seconds=left + 1), current)
                        continue
                    claimed = claim(conn, trigger, current, upto=upto, conf=conf)
                else:
                    soon(next_slot(trigger, current), current)
                    slot = due_slot(trigger, current, conf)
                    if slot:
                        claimed = claim(conn, trigger, current, slot=slot, conf=conf)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - 这一个看不了，看下一个
            print(f"[autorun] 看「{trigger.name}」没成: {exc!r}", file=sys.stderr, flush=True)
            continue
        if claimed is None:
            continue
        result = run_once(make_service(), claimed, slot=slot, files=files, now=current)
        if result.session_id is not None:
            try:
                conn = db.connect()
                try:
                    record_session(conn, claimed, result.session_id)
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001 - 少记一格不碍事
                pass
        results.append(result)
        if on_result is not None:
            on_result(result)
        if trigger.kind == KIND_FILES:
            wait = min(wait, 1.0)          # 跑的时候可能又进了文件：马上再看一遍（还在攒的会自己等）
    return results, wait


__all__ = ["Trigger", "RunResult", "settings", "allowed", "refusal", "load_mine", "find", "reload", "check",
           "set_trigger", "turn_off", "due_slot", "next_slot", "new_files", "settle_left", "claim", "skip_files",
           "record_session", "opening", "run_once", "summary", "parse_at", "parse_weekdays", "sweep", "is_running"]
