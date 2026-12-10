"""明言AI 每个对话里用户放进过哪些文件（2026-10-14，存在本机）。

由来：用户 2026-10-14 核对明言AI：「可否不错误读取会话历史中的文件，而是正确读取用户最近发的文件？」。
2026-09-23 起对话页记着「这个会话里放进来的文件」、每轮交给模型当缺省，但名单**只在内存里**——重启程序、
重新打开一个老对话，名单就空了，模型只能从历史回答里提到的旧编号去猜。现在存进本机一份。

口径：
- 文件 `<data_root>/cache/chat_session_files.json`，按 `db_identity.db_key()` 分库存（两个库的对话编号会撞号）。
- 一个对话一条：`files` = [{file_id, name, seq}]（先放的在前，`seq` = 放的时候这个对话里已经发过几句话），
  `sends` = 发过几句话。「最近那一批」= seq 最大的那几份，由对话页算（`activity/chat_activity.context_files`）。
- PDF 在卡片上选了页的那一份多两格（2026-10-24 用户「ai对话里需要有这个功能」）：`pages`（从 0 数）、`page_total`；
  没选的不带这两格，老文件照读。
- 「优化转换规则」那种对话（2026-11-01，`bll/rules/optimize.py`）：文件那一行多一格 `role`（human = 人工做的 / input = 输入），
  对话那一条多一格 `task`（改哪几类、临时信息）。`save` 重存文件名单时 `task` 照留；老文件没有这两格照读。
- 卡片上「核对项」勾过的那一份多一格 `check`（2026-11-04 用户「这一点需要在ai会话窗里面也能做到」）：
  {"items": [编号], "aspects": [样子的键], "columns": [列名]}，`check_files` 按它只核那几行、那几样；没勾的不带。
- 只存编号与文件名，不存路径、不存内容；每个库最多留 `_KEEP_SESSIONS` 个对话（老的先丢）。
- 读写失败一律当没有：这只是给模型的一个缺省，坏了最多回到「模型自己去找」，绝不拦住对话。写用临时文件 + 替换。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

#: 每个库最多记几个对话（一个对话一条，几十个字节）
_KEEP_SESSIONS = 300
#: 一个对话最多记几份文件（新的留着）
_KEEP_FILES = 40
#: 文件那一行认的角色（同 `bll/rules/optimize.ROLE_HUMAN` / `ROLE_INPUT`；这里写死一份，免得读名单时去 import 规则那一层）
_ROLES = ("human", "input")


def _path() -> Path:
    from bll.config import data_path
    from bll.context import current, user_dir

    if current() is not None:
        # 网页版（2026-10-26）：一个进程好几个人，名单按人存（`<data_root>/web/users/<人>/…`）
        return user_dir("chat_session_files.json")
    return Path(data_path("cache", "chat_session_files.json"))


def _read() -> dict:
    try:
        raw = json.loads(_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def clean_pages(raw) -> list[int]:
    """选了哪几页（从 0 数）：只认非负整数，去重、照先后排；别的一律丢（坏了就当整份）。"""
    out: set[int] = set()
    for i in raw or ():
        if isinstance(i, bool):
            continue
        try:
            n = int(i)
        except (TypeError, ValueError):
            continue
        if n >= 0:
            out.add(n)
    return sorted(out)


def clean_check(raw) -> dict:
    """「核对项」勾的：只认那三格、每格只认字串列表；一格都没有回空字典（= 全部核）。"""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key in ("items", "aspects", "columns"):
        vals = raw.get(key)
        if isinstance(vals, (list, tuple)):
            got = [str(v).strip() for v in vals if isinstance(v, (str, int)) and str(v).strip()]
            if got:
                out[key] = got[:2000]
    return out


def _row(f: dict) -> dict:
    """名单里一份文件那一条。编号认不出就抛（调用方跳过这一条）。"""
    out = {"file_id": int(f["file_id"]), "name": str(f.get("name") or ""), "seq": int(f.get("seq") or 0)}
    if f.get("role") in _ROLES:
        out["role"] = str(f["role"])
    check = clean_check(f.get("check"))
    if check:
        out["check"] = check
    pages = clean_pages(f.get("pages")) if isinstance(f.get("pages"), (list, tuple)) else []
    if pages:
        out["pages"] = pages
        try:
            out["page_total"] = max(0, int(f.get("page_total") or 0))
        except (TypeError, ValueError):
            out["page_total"] = 0
    return out


def _db() -> str:
    from bll.store.db_identity import db_key

    return db_key()


def load(session_id) -> tuple[list[dict], int]:
    """(这个对话里放过的文件, 发过几句话)。没有就 ([], 0)。"""
    try:
        entry = _read().get(_db(), {}).get(str(int(session_id)), {})
    except (TypeError, ValueError, AttributeError):
        return [], 0
    files = []
    for f in entry.get("files") or []:
        try:
            files.append(_row(f))
        except (TypeError, ValueError, KeyError):
            continue
    try:
        sends = int(entry.get("sends") or 0)
    except (TypeError, ValueError):
        sends = 0
    return files, sends


def save(session_id, files: list[dict], sends: int) -> None:
    """存这个对话的名单（整条替换）。失败只进 stderr。"""
    try:
        sid = str(int(session_id))
    except (TypeError, ValueError):
        return
    try:
        data = _read()
        mine = data.setdefault(_db(), {})
        old = mine.pop(sid, None)           # 挪到最后：最近用过的最后丢
        entry = {"files": [_row(f) for f in files[-_KEEP_FILES:]], "sends": int(sends)}
        if isinstance(old, dict) and isinstance(old.get("task"), dict):
            entry["task"] = old["task"]     # 重存文件名单不丢这个对话的任务
        mine[sid] = entry
        _write(data, mine)
    except Exception as exc:  # noqa: BLE001 - 记不下最多是下次打开这个对话名单是空的
        print(f"[chat] 对话文件名单没存下: {exc!r}", file=sys.stderr, flush=True)


def _write(data: dict, mine: dict) -> None:
    while len(mine) > _KEEP_SESSIONS:
        mine.pop(next(iter(mine)))
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def load_task(session_id) -> dict | None:
    """这个对话的任务（「优化转换规则」那种，`bll/rules/optimize.py`）；没有回 None。"""
    try:
        entry = _read().get(_db(), {}).get(str(int(session_id)), {})
    except (TypeError, ValueError, AttributeError):
        return None
    task = entry.get("task") if isinstance(entry, dict) else None
    return dict(task) if isinstance(task, dict) else None


def save_task(session_id, task: dict | None) -> None:
    """存这个对话的任务（None = 去掉）。文件名单照留。失败只进 stderr（任务没存下 = 这个对话照普通的「总结规则」答）。"""
    try:
        sid = str(int(session_id))
    except (TypeError, ValueError):
        return
    try:
        data = _read()
        mine = data.setdefault(_db(), {})
        entry = mine.pop(sid, None)
        entry = dict(entry) if isinstance(entry, dict) else {"files": [], "sends": 0}
        if task:
            entry["task"] = dict(task)
        else:
            entry.pop("task", None)
        mine[sid] = entry
        _write(data, mine)
    except Exception as exc:  # noqa: BLE001
        print(f"[chat] 对话的任务没存下: {exc!r}", file=sys.stderr, flush=True)


def forget(session_id) -> None:
    """对话删掉了：名单一起丢。"""
    try:
        sid = str(int(session_id))
        data = _read()
        mine = data.get(_db(), {})
        if sid not in mine:
            return
        mine.pop(sid, None)
        p = _path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception as exc:  # noqa: BLE001
        print(f"[chat] 对话文件名单没删掉: {exc!r}", file=sys.stderr, flush=True)
