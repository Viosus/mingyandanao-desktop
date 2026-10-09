"""全公司共享的规则效果账：把本机回执补传进 `rule_usage`，再按规则按版本数（2026-10-09 规则中心第 ⑥ 件）。

为什么不在转换那一刻写库：转格式那条路**不走 RDS 往返**（2026-09-20 口径：转一份文书要读规则，走一次库往返等于把
「模型慢」变成「连库慢也算进去」，网断了也该照上一次的规矩接着转）。所以转换照旧只记本机回执
（`bll/formats/convert_log.py`），这里**另起一步把本机回执里新增的行补传上去**：有连接的时候跑（启动、登录之后的
后台线程），断网的机器下次连上再补，一行不丢也不重。

口径：
- **本机回执是真身、库里是汇总**：补到哪一行记在 `<data_root>/knowledge/usage_synced.json`（回执的时间 + 那一秒里第几行），
  提交成了才挪；写不进去就下次再补。
- 一次转换里带了的每条规则一行：复查真跑过记 `checked`，第一遍没守住记 `violated`，没守住而改完不剩记 `fixed`。
- **老回执里的规则编号是 `db:N`**（搬家前 `knowledge_pages` 的编号）：按 `rules.legacy_ids` 换成 `rule:M`，换不出原样记。
- 数账（`tally`）按规则按版本数，读不出库就退回本机那份（`bll/knowledge/rule_stats.load`）并说是本机的。
- 只记规则的编号、指纹、次数，不记原文（同回执的口径）。

纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

from bll.rules.store import RULES, USAGE

STATE_FILE = "usage_synced.json"
BATCH = 500


def _state_path() -> Path | None:
    try:
        from bll.knowledge import snapshot

        p = snapshot.path()
        return p.parent / STATE_FILE if p is not None else None
    except Exception:  # noqa: BLE001
        return None


def _read_state() -> dict:
    path = _state_path()
    if path is None or not path.is_file():
        return {}
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _write_state(state: dict) -> None:
    path = _state_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _receipts() -> list[dict]:
    """本机回执，按时间先后（老的那一份在前）。坏行跳过。"""
    from bll.formats.convert_log import log_path

    path = log_path()
    if path is None:
        return []
    old = path.with_name(path.stem + ".上一份" + path.suffix)
    rows: list[dict] = []
    for p in (old, path):
        if not p.is_file():
            continue
        try:
            lines = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip().lstrip("﻿")
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("时间"):
                rows.append(row)
    return rows


def _legacy_map(conn) -> dict[str, str]:
    """搬家前的 `db:N` → `rule:M`（`rules.legacy_ids` 里记着）。"""
    out: dict[str, str] = {}
    for r in conn.execute(f"SELECT id, legacy_ids FROM {RULES}").fetchall():
        for old in str(r["legacy_ids"] or "").split(","):
            if old.strip().isdigit():
                out[f"db:{old.strip()}"] = f"rule:{int(r['id'])}"
    return out


def _rows_of(receipt: dict, legacy: dict[str, str], machine: str, actor: str) -> list[tuple]:
    rules = receipt.get("带了哪几条规则") or []
    vers = receipt.get("规则版本") if isinstance(receipt.get("规则版本"), dict) else {}
    review = receipt.get("复查") if isinstance(receipt.get("复查"), dict) else None
    ran = bool(review and review.get("跑了"))
    breached = set(review.get("第一遍没守住") or []) if ran else set()
    left = set(review.get("改完还剩") or []) if ran else set()
    out = []
    for rid in rules if isinstance(rules, list) else []:
        rid = str(rid)
        ref = legacy.get(rid, rid)
        bad = rid in breached
        out.append((str(receipt.get("时间") or ""), machine, actor, "format", str(receipt.get("单据") or ""),
                    ref, str(vers.get(rid) or ""), int(ran), int(bad), int(bad and rid not in left)))
    return out


def sync(conn, *, actor: str = "") -> tuple[int, str]:
    """把本机回执里还没补传的行补进 `rule_usage`。返回 (补了几行, 没成的原因)。永不抛。"""
    try:
        receipts = _receipts()
        state = _read_state()
        last_at, last_n = str(state.get("at") or ""), int(state.get("n") or 0)
        fresh: list[dict] = []
        seen_at: dict[str, int] = {}
        for row in receipts:
            at = str(row.get("时间"))
            seen_at[at] = seen_at.get(at, 0) + 1
            if at > last_at or (at == last_at and seen_at[at] > last_n):
                fresh.append(row)
        if not fresh:
            return 0, ""
        legacy = _legacy_map(conn)
        machine = socket.gethostname()
        rows = [r for receipt in fresh for r in _rows_of(receipt, legacy, machine, actor)]
        for start in range(0, len(rows), BATCH):
            conn.executemany(f"INSERT INTO {USAGE}(at, machine, actor, feature, layout, ref, fp, checked, violated,"
                             " fixed) VALUES(?,?,?,?,?,?,?,?,?,?)", rows[start:start + BATCH])
        conn.commit()
        newest = fresh[-1]["时间"]
        _write_state({"at": newest, "n": seen_at.get(newest, 0)})
        return len(rows), ""
    except Exception as exc:  # noqa: BLE001 - 补不上就下次再补
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        from bll.rules.store import _trouble  # noqa: PLC0415

        return 0, _trouble(exc, "效果账没补传上去")


def tally(conn=None) -> tuple[dict, str]:
    """{规则编号: `rule_stats.RuleTally`}，按全公司数；读不出库就用本机那份。返回 (账, 说明)。"""
    from bll.knowledge.rule_stats import RuleTally, Tally, load

    if conn is None:
        return load(), "本机"
    try:
        rows = conn.execute(f"SELECT ref, fp, COUNT(*) AS carried, SUM(checked) AS reviewed, SUM(violated) AS bad,"
                            f" SUM(violated) - SUM(fixed) AS left_over, MAX(at) AS last FROM {USAGE}"
                            " GROUP BY ref, fp").fetchall()
    except Exception:  # noqa: BLE001
        return load(), "本机"
    out: dict[str, RuleTally] = {}
    for r in rows:
        acc = out.setdefault(str(r["ref"]), RuleTally())
        t = Tally(carried=int(r["carried"] or 0), reviewed=int(r["reviewed"] or 0), breached=int(r["bad"] or 0),
                  left=int(r["left_over"] or 0), last=str(r["last"] or ""))
        if r["fp"]:
            acc.versions[str(r["fp"])] = t
        else:
            acc.unknown = t
    return out, "全公司"
