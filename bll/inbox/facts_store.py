"""模型读一份文件读到了什么：存公司库 `inbox_facts`，表不在就退回本机（2026-09-28）。

- **按文件内容指纹（sha256）存**：同一份文件只读一次；两台机器看同一单时拿同一份，结论一样、不重复花 token。
  清单改了（`spec_version` 变）才重读——老的那份缺新加的项。
- 同一张表另存**每一单的工厂能力判断**（2026-10-15，键 `cap-order-<库>-<订单>`，`bll/inbox/capability_ai.order_key`）：
  sha256 那一格放的是这个键，不是文件指纹。
- **`inbox_facts` 是可选表**（`db._OPTIONAL_TABLES`）：共库上 `erpf_app` 没有建表权，管理员执行
  `--print-ddl` / `--print-grants` 里那两条之前它不在。**没有这张表只是少一个功能**：退回本机
  `<data_root>/cache/inbox/facts/<sha256>.json`，并如实说「只存在这台机器上」（`where()`）。
  认 1146 / no such table / 1142 的写法照 `bll/knowledge/store`（那边的判据绑着它自己的表名，这里另写一份）。
- 一行的 `facts_json` 长这样（`ai_read.FileFacts.to_dict`）：
  `{"items": [{"key", "value", "quote"}…], "transcribed": bool, "dropped": [..], "note": "…", "ok": bool}`
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

TABLE = "inbox_facts"

#: 这一轮有没有撞上「表不在 / 没权限」（撞上一次就不再每份文件都去试一遍库）
_TABLE_MISSING = {"hit": False}


def cache_dir() -> Path:
    """本机缓存目录（测试里 conftest 换成临时目录——新的数据盘文件不隔离，用例就会往真数据盘写）。"""
    from bll.config import data_root

    return data_root() / "cache" / "inbox"


def _local_path(sha: str) -> Path:
    return cache_dir() / "facts" / f"{sha}.json"


def is_missing_table(exc: Exception) -> bool:
    said = str(exc).lower()
    return TABLE in said and ("no such table" in said or "doesn't exist" in said or "1146" in said)


def is_denied(exc: Exception) -> bool:
    said = str(exc).lower()
    return TABLE in said and ("1142" in said or "command denied" in said)


def where() -> str:
    """AI 读到的东西现在存在哪儿（页签上如实说一句用）。"""
    if _TABLE_MISSING["hit"]:
        return ("AI 读到的内容只存在这台机器上：公司库里还没有 erpf_inbox_facts 这张表"
                "（或应用账号没有它的权限），换台机器要重新读一遍")
    return ""


def _db_get(conn, sha: str, spec_version: int) -> dict | None:
    row = conn.execute(f"SELECT facts_json FROM {TABLE} WHERE sha256 = ? AND spec_version = ?"
                       " ORDER BY id DESC LIMIT 1", (sha, int(spec_version))).fetchone()
    if row is None:
        return None
    try:
        got = json.loads(row["facts_json"] or "{}")
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def get(conn: sqlite3.Connection, sha: str, spec_version: int) -> dict | None:
    """读一份文件的读后记录。没有返回 None。先库、后本机。"""
    sha = str(sha or "").strip()
    if not sha:
        return None
    if not _TABLE_MISSING["hit"]:
        try:
            got = _db_get(conn, sha, spec_version)
            if got is not None:
                return got
        except Exception as exc:  # noqa: BLE001 - 表不在 / 没权限就退回本机；别的错也不拦
            if is_missing_table(exc) or is_denied(exc):
                _TABLE_MISSING["hit"] = True
            else:
                print(f"[inbox] 读 inbox_facts 出错：{exc!r}", file=sys.stderr, flush=True)
    path = _local_path(sha)
    try:
        if path.is_file():
            got = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(got, dict) and int(got.get("spec_version") or 0) == int(spec_version):
                return got
    except (OSError, ValueError):
        return None
    return None


#: 一条 IN 查询最多带几个指纹（语句别太长；一单的文件一般几份到几十份）
_MANY_CHUNK = 200


def get_many(conn: sqlite3.Connection, shas, spec_version: int, *, extra: dict | None = None) -> dict:
    """几份文件的读后记录一次取齐：{指纹: 记录}，没有的不在里面。先库（一条 `IN` 查询，按块）、后本机。

    2026-10-04 复核：收件箱「不算缺」小窗打开之前在界面线程上数这一单还有几份文件没读到（`ai_read.unread`），
    原先逐份 `get`、每份一趟库——共库上一份四十毫秒，四十多份文件的单要等将近两秒窗才出来。口径同 `get`
    （同一份取最新的那一行、本机那份要对得上 spec_version、表不在 / 没权限就只看本机）。

    `extra`：{键: 它的 spec_version}，同一趟顺手取的别的记录（2026-10-15：这一单存着的工厂能力判断，
    `capability_ai.order_key`——界面线程那条 evaluate 不为它多跑一趟库）。"""
    versions: dict = {k: int(spec_version) for k in {str(s or "").strip() for s in (shas or [])} - {""}}
    for key, ver in (extra or {}).items():
        key = str(key or "").strip()
        if key:
            versions[key] = int(ver)
    want = sorted(versions)
    out: dict = {}
    if not want:
        return out
    vers = sorted(set(versions.values()))
    if not _TABLE_MISSING["hit"]:
        try:
            for i in range(0, len(want), _MANY_CHUNK):
                part = want[i:i + _MANY_CHUNK]
                marks = ",".join("?" * len(part))
                vmarks = ",".join("?" * len(vers))
                rows = conn.execute(f"SELECT sha256, spec_version, facts_json FROM {TABLE}"
                                    f" WHERE spec_version IN ({vmarks}) AND sha256 IN ({marks}) ORDER BY id",
                                    [*vers, *part]).fetchall()
                for row in rows:                       # 按编号排：同一份文件留最新的那一行（同 `_db_get`）
                    if int(row["spec_version"] or 0) != versions.get(str(row["sha256"])):
                        continue
                    try:
                        got = json.loads(row["facts_json"] or "{}")
                    except ValueError:
                        continue
                    if isinstance(got, dict):
                        out[str(row["sha256"])] = got
        except Exception as exc:  # noqa: BLE001 - 同 `get`
            if is_missing_table(exc) or is_denied(exc):
                _TABLE_MISSING["hit"] = True
            else:
                print(f"[inbox] 读 inbox_facts 出错：{exc!r}", file=sys.stderr, flush=True)
    for sha in want:
        if sha in out:
            continue
        path = _local_path(sha)
        try:
            if path.is_file():
                got = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(got, dict) and int(got.get("spec_version") or 0) == versions[sha]:
                    out[sha] = got
        except (OSError, ValueError):
            continue
    return out


def put(conn: sqlite3.Connection, sha: str, facts: dict, *, model: str, spec_version: int) -> str:
    """存一份读后记录。返回存在哪儿：「公司库」/「本机」/ 空串（都没存成）。绝不抛。"""
    sha = str(sha or "").strip()
    if not sha:
        return ""
    payload = dict(facts)
    payload["spec_version"] = int(spec_version)
    payload["model"] = str(model or "")
    text = json.dumps(payload, ensure_ascii=False)
    if not _TABLE_MISSING["hit"]:
        try:
            conn.execute(f"DELETE FROM {TABLE} WHERE sha256 = ? AND spec_version = ?", (sha, int(spec_version)))
            conn.execute(f"INSERT INTO {TABLE}(sha256, spec_version, model, facts_json) VALUES(?,?,?,?)",
                         (sha, int(spec_version), str(model or ""), text))
            conn.commit()
            return "公司库"
        except Exception as exc:  # noqa: BLE001
            if is_missing_table(exc) or is_denied(exc):
                _TABLE_MISSING["hit"] = True
            else:
                print(f"[inbox] 写 inbox_facts 出错：{exc!r}", file=sys.stderr, flush=True)
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
    path = _local_path(sha)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        return "本机"
    except OSError as exc:
        print(f"[inbox] 本机也没存成：{exc!r}", file=sys.stderr, flush=True)
        return ""


def reset_probe() -> None:
    """重新试一次公司库（「让 AI 读一遍」时调：管理员可能刚把表建好）。"""
    _TABLE_MISSING["hit"] = False
