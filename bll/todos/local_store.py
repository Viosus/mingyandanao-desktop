"""自己手写的待办：`<data_root>/todos.json`（2026-09-27 第二轮 S5 #5）。纯 bll，零 Qt。

为什么是一份 JSON 文件而不是一张表
----------------------------------
共库上 `erpf_app` 没有 CREATE 权（2026-09-20 `erpf_doc_rules` 那条实查过），新表要管理员执行 DDL，
在那之前所有机器上这个功能就是「表还没建」。手写待办是这台机器上这个人自己的备忘，
不需要跟着账号走，落在数据盘上一份小文件就够。**不建表。**

口径
----
- **写一律原子**：先写 `todos.json.tmp` 再 `os.replace`，半截文件比没有文件糟；
- **读坏了当空清单、把坏文件挪成 `.bak`**（`todos.json.bak`，已有就带时间戳另起名），
  一个字不丢；挪走之后下一次读就是「文件不在」= 空清单，不会每次都报一遍；
- **文件不在 = 空清单**，不报错；数据盘目录本身不在（换机换盘那条事故）**不替它 mkdir**，
  说清楚存不进去——同 `db.connect()` 把不存在的目录建出来、开一个空库那条教训；
- **哪一步不顺都说在 `last_note()` 里**（中文人话，异常类名只进 stderr），每次操作重置：
  空串 = 这一次顺利。调用方（`activity/todo_feed.py`）每次操作之后读它一次。
- 文件里只存六样：key / title / done / created_at / remind_at / notified；认不出的条目跳过并在说明里数出来。
  **2026-10-12 加了后两样**（提醒时间、提醒弹过没有；文件 version 1 → 2）：老文件照读（没有就是不提醒）；
  反过来 0.16.0 及以前的程序重写这份文件时会把这两格丢掉——所有机器同一天升级，说在明处。
  提醒时间写坏了的当没带（`model.remind_text` 认不出），不把整条丢掉。
- **两个程序实例开在同一个数据盘上时是「后写的赢」**：每次操作都是读整份、改、写整份，没有锁；
  临时文件名带进程号只保证不互相截断，不保证不互相覆盖。本程序没有单实例闸门，这一条说在明处。

路径判据只在 `path()` 一处，测试的 autouse 夹具（`tests/conftest.py::_isolate_todos_file`）就是
把它指到临时目录——本仓已经出过五次「测试写进真数据盘」。

按账号分文件（2026-12-08）
------------------------
用户：「现在ai会话历史、录音记录、待办事项没有做到用户之间隔离，需要马上做」。原先整台电脑一份 `todos.json`：
换个账号登录，上一个人没传上去的待办就摆在新账号的清单里、还被当成新账号的待办传上服务器。现在：
- **单机模式**（没开账号系统，一台机器一个人）照旧 `<data_root>/todos.json`；
- **没登录**：`<data_root>/todos/未登录.json`；
- **登录了**：`<data_root>/todos/<公司_账号_短哈希>.json`（目录名同网页版 `bll.context.user_slug`）。
升级之前那份整台电脑共用的 `todos.json`（开了账号系统的电脑上）用户拍板「让只有明之言的人可以看到，以后新待办就各人管各人的」：
谁都不带上它，只有**明之言的人**（`app.yaml` 的 `todos_legacy`：公司是这几家、或账号名以这几个开头）第一次在这台电脑上
登录时接过去——并进他自己那一份（之后照常传上他的服务器清单），原来那份删掉。`<data_root>/todos/` 这一层目录由这里建，
数据盘根本身不在照旧不建。
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from bll.todos.model import KIND_MANUAL, TodoItem, remind_text

FILE_NAME = "todos.json"
_VERSION = 2

#: 2026-09-28 铁律 12：只说为什么没加上，「写一句要做的事再加」是下一步，删
EMPTY_TITLE_MSG = "待办内容不能是空的。"

#: 上一次操作的说明（空串 = 顺利）。见文件头。
_last_note = ""
#: 读不出来、又没能挪成 .bak 的那份文件（路径串）。之后的写一律不许盖掉它——原先挪不走就照写，
#: 一加待办就把人另存成 ANSI 的旧待办整份盖没，提示却还说「它还留在…」（0.9.0 放行审）
_stuck = ""


def _log(msg: str) -> None:
    print(f"[todos.local_store] {msg}", file=sys.stderr, flush=True)


#: 按账号分的那一层目录（`<data_root>/todos/`）与没登录时那一份的名字（2026-12-08）
DIR_NAME = "todos"
GUEST_NAME = "未登录.json"
#: 升级之前那份整台电脑共用的文件只给这几家 / 这几种账号接过去（`app.yaml` 的 `todos_legacy`，代码层同缺省）
LEGACY_DEFAULTS = {"server_ids": ["mzy"], "account_prefixes": ["mzy"]}
#: 这一次运行里查过「要不要接过老文件」的账号（一个进程一个账号只查一次）
_legacy_checked: set = set()


def account() -> tuple[str, str, str]:
    """(哪一种, 账号, 公司)：哪一种 = standalone（单机模式）/ guest（没登录）/ user（登录了）。判不出按没登录算。"""
    try:
        from bll.auth.service import current_identity

        ident = current_identity()
    except Exception:  # noqa: BLE001 - 账号模块自己出错：按没登录算，不把别人的待办摆出来
        return "guest", "", ""
    if getattr(ident, "via", "") == "standalone":
        return "standalone", "", ""
    name = str(getattr(ident, "username", "") or "").strip()
    if not getattr(ident, "authenticated", False) or not name:
        return "guest", "", ""
    return "user", name, str(getattr(ident, "server_id", "") or "").strip()


def account_file(base: Path, standalone: Path) -> Path:
    """这个账号在 `base` 这一层目录里的那一份（单机模式交回 `standalone`）。`notified.py` 同用这一份判据。"""
    kind, name, sid = account()
    if kind == "standalone":
        return standalone
    if kind == "guest":
        return base / GUEST_NAME
    from bll.context import user_slug

    return base / f"{user_slug(sid, name)}.json"


def legacy_viewer(name: str, server_id: str) -> bool:
    """这个账号算不算「明之言的人」（升级之前那份共用待办只给他们接，见文件头）。"""
    try:
        from bll.config import load_app_config

        cfg = (load_app_config() or {}).get("todos_legacy")
    except Exception:  # noqa: BLE001
        cfg = None
    cfg = cfg if isinstance(cfg, dict) else {}
    sids = cfg.get("server_ids", LEGACY_DEFAULTS["server_ids"])
    heads = cfg.get("account_prefixes", LEGACY_DEFAULTS["account_prefixes"])
    sids = [str(x).strip().lower() for x in (sids if isinstance(sids, list) else []) if str(x or "").strip()]
    heads = [str(x).strip().lower() for x in (heads if isinstance(heads, list) else []) if str(x or "").strip()]
    low = str(name or "").strip().lower()
    return (str(server_id or "").strip().lower() in sids) or any(low.startswith(h) for h in heads)


def path() -> Path:
    """文件在哪。**判据只此一处**（测试夹具打这里）。

    网页版（2026-10-26，`bll/context.py`）绑了请求上下文时按人存：`<data_root>/web/users/<人>/todos.json`。
    电脑版 2026-12-08 起按账号分（见文件头「按账号分文件」）。"""
    from bll.config import data_root
    from bll.context import current, user_dir

    if current() is not None:
        return user_dir(FILE_NAME)
    return desktop_path(data_root())


def desktop_path(root: Path) -> Path:
    """电脑版在数据盘根 `root` 底下用哪一份（见文件头「按账号分文件」）；明之言的人第一次来顺手接过老文件。"""
    p = account_file(root / DIR_NAME, root / FILE_NAME)
    if p.parent.name == DIR_NAME:
        _take_legacy(root, p)
    return p


def _take_legacy(root: Path, mine: Path) -> None:
    """明之言的人第一次在这台电脑上登录：把升级之前那份共用的 `todos.json` 并进他自己那一份、删掉原来那份。
    别人登录、没登录一律不碰它。并不进去（读不出、写不进）就留着原样、下次再试。"""
    kind, name, sid = account()
    if kind != "user" or (sid, name) in _legacy_checked:
        return
    _legacy_checked.add((sid, name))
    legacy = root / FILE_NAME
    if not legacy.is_file() or not legacy_viewer(name, sid):
        return
    global _last_note
    old = _read(legacy)
    note = _last_note
    if note:                                    # 读不出（已挪成 .bak）或有认不出的条目：说一句、照样接得住的接
        _log(f"接老待办：{note}")
    if old:
        items = _read(mine) if mine.exists() else []
        have = {t.key for t in items}
        items.extend(t for t in old if t.key not in have)
        if not _ensure_dir(mine):
            _legacy_checked.discard((sid, name))
            return
        if _write(mine, items):
            _legacy_checked.discard((sid, name))   # 没写进去：老文件留着，下次再接
            return
    try:
        legacy.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        _log(f"老待办文件删不掉：{type(exc).__name__}: {exc}")
    _last_note = ""


def _ensure_dir(p: Path) -> bool:
    """按账号分的那一层目录不在就建（数据盘根本身不在不建）。返回目录在不在。"""
    if p.parent.is_dir():
        return True
    if not p.parent.parent.is_dir():
        return False
    try:
        p.parent.mkdir(exist_ok=True)
    except OSError as exc:
        _log(f"建不了 {p.parent}：{type(exc).__name__}: {exc}")
        return False
    return True


def last_note() -> str:
    """上一次 load / add / set_done / remove / save 的说明；空串 = 顺利。"""
    return _last_note


# ------------------------------------------------------------------ 序列化

def _to_dict(item: TodoItem) -> Dict[str, Any]:
    return {"key": item.key, "title": item.title, "done": bool(item.done),
            "created_at": item.created_at, "remind_at": item.remind_at, "notified": bool(item.notified)}


def _clean_remind(value) -> str:
    try:
        return remind_text(value if isinstance(value, str) else "")
    except ValueError:
        return ""


def _from_dict(d: Any) -> Optional[TodoItem]:
    if not isinstance(d, dict):
        return None
    key = d.get("key")
    title = d.get("title")
    if not isinstance(key, str) or not key.strip() or not isinstance(title, str):
        return None
    created = d.get("created_at")
    remind = _clean_remind(d.get("remind_at"))
    return TodoItem(kind=KIND_MANUAL, key=key.strip(), title=title,
                    done=d.get("done") is True,
                    created_at=created if isinstance(created, str) else "",
                    remind_at=remind, notified=bool(remind) and d.get("notified") is True)


def new_item(title: str, remind_at="") -> TodoItem:
    """造一条（不落盘）。空白标题、认不出的提醒时间 → ValueError（中文）。"""
    text = str(title or "").strip()
    if not text:
        raise ValueError(EMPTY_TITLE_MSG)
    remind = remind_text(remind_at)
    from bll.clock import now_str

    return TodoItem(kind=KIND_MANUAL, key=f"manual:{uuid.uuid4().hex}", title=text,
                    created_at=now_str(), remind_at=remind)


# ------------------------------------------------------------------ 读

def _bak_name(p: Path) -> Path:
    bak = p.with_name(p.name + ".bak")
    if not bak.exists():
        return bak
    from bll.clock import stamp

    # 时间戳只到秒：同一秒内第二份坏文件要另起名，不许把第一份盖掉（「一个字不丢」）
    cand = p.with_name(f"{p.name}.{stamp()}.bak")
    n = 1
    while cand.exists():
        n += 1
        cand = p.with_name(f"{p.name}.{stamp()}.{n}.bak")
    return cand


def _quarantine(p: Path, why: str) -> str:
    """坏文件挪成 .bak；挪不动就留在原地并说明（之后的写不许盖掉它，见 `_stuck`）。返回给人看的那句话。"""
    global _stuck
    try:
        bak = _bak_name(p)
        os.replace(str(p), str(bak))
    except OSError as exc:
        _log(f"坏文件挪不走：{type(exc).__name__}: {exc}")
        _stuck = str(p)
        return f"手写待办文件读不出来（{why}），这次按空清单算；它还留在 {p}，没能另存。"
    _log(f"坏文件已另存为 {bak.name}")
    return f"手写待办文件读不出来（{why}），已把它另存为 {bak.name}，这次按空清单算。"


def _read(p: Path) -> List[TodoItem]:
    """读文件；设 `_last_note`。文件不在 = 空。读成了（或文件已经不在）就解除 `_stuck`。"""
    global _last_note, _stuck
    _last_note = ""
    try:
        raw = p.read_text(encoding="utf-8-sig")      # 记事本另存的带 BOM，不能因此把整份判成坏文件
    except FileNotFoundError:
        _stuck = ""
        return []
    except UnicodeDecodeError as exc:
        # 记事本按 ANSI / Unicode 另存、或盘上坏了几个字节：解码错是 ValueError 不是 OSError，
        # 不在这儿接住就一路抛出去，坏文件永远不挪开、之后每一次加待办都失败（0.9.0 放行审）。
        _log(f"{p} 不是 UTF-8 编码的文本：{exc}")
        _last_note = _quarantine(p, "不是 UTF-8 编码的文本")
        return []
    except OSError as exc:
        _log(f"读不了 {p}：{type(exc).__name__}: {exc}")
        _last_note = f"手写待办文件读不了（{p}），这次按空清单算。"
        return []
    try:
        data = json.loads(raw) if raw.strip() else {"items": []}
    except ValueError as exc:
        _log(f"{p} 不是合法的 JSON：{exc}")
        _last_note = _quarantine(p, "不是合法的 JSON")
        return []
    items_raw = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items_raw, list):
        _log(f"{p} 的形状不对：顶层 {type(data).__name__}")
        _last_note = _quarantine(p, "形状不对")
        return []
    out: List[TodoItem] = []
    skipped = 0
    for d in items_raw:
        item = _from_dict(d)
        if item is None:
            skipped += 1
            continue
        out.append(item)
    _stuck = ""                                      # 读成了：那份文件已经不是「读不出来又挪不走」的了
    if skipped:
        _last_note = f"手写待办文件里有 {skipped} 条认不出，已跳过。"
    return out


def load() -> List[TodoItem]:
    """读全部（顺序照文件）。读不出来按空清单算，原因在 `last_note()`。"""
    return _read(path())


# ------------------------------------------------------------------ 写

def _write(p: Path, items: List[TodoItem]) -> str:
    """原子写；成功返回空串，失败返回中文原因（异常只进 stderr）。"""
    if _stuck and _stuck == str(p) and p.exists():
        # 2026-09-28 铁律 12：只说没写进去、为什么、后果；「把那个文件挪走或删掉…」是下一步，删
        return (f"手写待办文件读不出来又没能另存（{p}），为了不把它盖掉，这次没写进去，"
                "重启后会丢。")
    if p.parent.name == DIR_NAME:
        _ensure_dir(p)                           # 按账号分的那一层（2026-12-08）由这里建，数据盘根不在不建
    if not p.parent.is_dir():
        _log(f"目录不在：{p.parent}")
        return f"数据盘目录不存在（{p.parent}），手写待办存不进去，重启后会丢。"
    payload = {"version": _VERSION, "items": [_to_dict(t) for t in items]}
    # 临时文件名带进程号：两个程序实例同时写时别互相截断对方的半截；fsync 之后再换名，
    # 断电不会留下一个 0 字节的 todos.json（那会被当成空清单、一句话不说）
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    try:
        with open(str(tmp), "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(p))
    except OSError as exc:
        _log(f"写不进 {p}：{type(exc).__name__}: {exc}")
        try:
            tmp.unlink()
        except OSError:
            pass
        return f"手写待办没存进 {p}（{_why(exc)}），重启后会丢。"
    return ""


def _why(exc: OSError) -> str:
    if isinstance(exc, PermissionError):
        return "没有写权限"
    if getattr(exc, "errno", None) == 28:
        return "磁盘满了"
    return "写文件失败"


def save(items: List[TodoItem]) -> bool:
    """整份写回。成功 True；失败 False 且原因在 `last_note()`。"""
    global _last_note
    _last_note = _write(path(), list(items))
    return not _last_note


def _join(*notes: str) -> str:
    return "；".join(n for n in notes if n)


def add(title: str, remind_at="") -> TodoItem:
    """加一条并落盘。空白标题、认不出的提醒时间 → ValueError；落盘失败不抛，条目照样返回、原因在 `last_note()`。"""
    global _last_note
    item = new_item(title, remind_at)
    p = path()
    items = _read(p)
    read_note = _last_note
    items.append(item)
    _last_note = _join(read_note, _write(p, items))
    return item


def set_done(key: str, done: bool) -> bool:
    """勾 / 取消勾。返回文件里有没有这一条（没有就什么都不写）；落盘失败不抛，原因在 `last_note()`。"""
    global _last_note
    p = path()
    items = _read(p)
    read_note = _last_note
    hit = [t for t in items if t.key == key]
    if not hit:
        _last_note = read_note
        return False
    for t in hit:
        t.done = bool(done)
    _last_note = _join(read_note, _write(p, items))
    return True


def remove(key: str) -> bool:
    """删一条。返回文件里有没有这一条（没有就什么都不写）；落盘失败不抛，原因在 `last_note()`。"""
    global _last_note
    p = path()
    items = _read(p)
    read_note = _last_note
    kept = [t for t in items if t.key != key]
    if len(kept) == len(items):
        _last_note = read_note
        return False
    _last_note = _join(read_note, _write(p, kept))
    return True


def remove_many(keys) -> int:
    """删几条（2026-11-05 三端互通：搬到服务器上的那几条从本机文件里拿掉）。返回删了几条；一条都没有就什么都不写。"""
    global _last_note
    wanted = {str(k) for k in (keys or [])}
    p = path()
    items = _read(p)
    read_note = _last_note
    kept = [t for t in items if t.key not in wanted]
    gone = len(items) - len(kept)
    if not gone:
        _last_note = read_note
        return 0
    _last_note = _join(read_note, _write(p, kept))
    return gone


def _change(key_test, apply) -> list:
    """读整份、改命中的那几条、写回。返回命中的条目（没命中什么都不写）；落盘失败不抛，原因在 `last_note()`。"""
    global _last_note
    p = path()
    items = _read(p)
    read_note = _last_note
    hit = [t for t in items if key_test(t)]
    if not hit:
        _last_note = read_note
        return []
    for t in hit:
        apply(t)
    _last_note = _join(read_note, _write(p, items))
    return hit


def update(key: str, *, title=None, remind_at=None) -> bool:
    """改一条的内容 / 提醒时间（给了哪个改哪个）。提醒时间一变就清掉「弹过」——到新的那一刻再弹。
    空白标题、认不出的提醒时间 → ValueError（什么都不写）。返回文件里有没有这一条。"""
    new_title = None if title is None else str(title).strip()
    if new_title is not None and not new_title:
        raise ValueError(EMPTY_TITLE_MSG)
    new_remind = None if remind_at is None else remind_text(remind_at)

    def apply(t: TodoItem) -> None:
        if new_title is not None:
            t.title = new_title
        if new_remind is not None and new_remind != t.remind_at:
            t.remind_at = new_remind
            t.notified = False

    return bool(_change(lambda t: t.key == key, apply))


def mark_notified(keys) -> int:
    """这几条的提醒弹过了（下次启动不再弹）。返回记上了几条。"""
    wanted = {str(k) for k in (keys or [])}

    def apply(t: TodoItem) -> None:
        t.notified = True

    return len(_change(lambda t: t.key in wanted, apply))


def snooze(keys, remind_at: str) -> int:
    """「稍后再提醒」：这几条的提醒时间挪到 `remind_at`、清掉「弹过」。返回挪了几条。"""
    when = remind_text(remind_at)
    wanted = {str(k) for k in (keys or [])}

    def apply(t: TodoItem) -> None:
        t.remind_at = when
        t.notified = False

    return len(_change(lambda t: t.key in wanted, apply))


def clear_done() -> int:
    """删掉做完的那几条。返回删了几条（一条都没有就什么都不写）。"""
    global _last_note
    p = path()
    items = _read(p)
    read_note = _last_note
    kept = [t for t in items if not t.done]
    gone = len(items) - len(kept)
    if not gone:
        _last_note = read_note
        return 0
    _last_note = _join(read_note, _write(p, kept))
    return gone
