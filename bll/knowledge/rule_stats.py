"""每条 AI 规则的效果账：带了几次、复查查出几次没守住、改完还剩几次（2026-10-07）。

由来：用户给的那份「上下文过长」建议单里第 10 条（规则版本、能回溯是哪次改动让效果变差）与第 13 条
（记每条规则的命中率与违反率，长期无效或高冲突的给管理员一个清理的依据）。查下来回执早就记了
「这一次带了哪几条规则」，缺两样：① 记的只是规则的 id，规则被人改过之后，新旧两版的账混在一起；
② 复查（`bll/formats/rule_review.py`）查出哪条没守住，只说给人听、没记下来。两样都补在
`转格式记录.log`（`bll/formats/convert_log.py`）上，这里只负责**读回来按规则数**。

口径：
- **版本 = 标题 + 正文的指纹**（`version_of`，sha1 前 8 位）。不用库里的 `updated_at`：随包规则没有它、
  本机文件的改动时间换机就变；指纹对同一段字恒同一个值，改一个字就换一个。
- **只数复查真跑过的那几次**算「查了几次」——没开复查的版式（订货明细、整理成文）只记「带了」，
  拿它当分母会把违反率算低。
- **只是本机的账**：日志在这台机器的数据盘上（共库上 `erpf_app` 没有建表权，另起一张统计表要管理员）。
  界面上照实写「本机」，别说成全公司。
- **不自动改规则的状态**：数字给人看，删不删、改不改由有权限的人定（铁律 2 的精神——程序不替人动规则库）。
- 读不出、日志不在、某一行坏了一律跳过，永不抛。按日志的 (大小, 改动时间) 记住上一次读的结果。

纯 bll、零 Qt、不联网、不落库。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path


def version_of(page) -> str:
    """这一条规则这一版的指纹：标题 + 正文，sha1 前 8 位。"""
    text = f"{str(getattr(page, 'title', '') or '').strip()}\n{str(getattr(page, 'body', '') or '').strip()}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def versions(pages) -> dict[str, str]:
    """{规则 id: 这一版的指纹}，给回执记。"""
    return {str(p.id): version_of(p) for p in (pages or []) if getattr(p, "id", "")}


def review_ids(review, pages) -> dict | None:
    """把复查结果（`rule_review.ReviewResult`）换成按规则 id 记的一小段，给回执记。没复查返回 None。

    复查点名用的是规则标题；同一份提示词里标题撞名时记第一条（与复查交回来时认的那一条一致）。"""
    if review is None:
        return None
    by_title: dict[str, str] = {}
    for p in pages or []:
        by_title.setdefault(str(getattr(p, "title", "") or "").strip(), str(getattr(p, "id", "") or ""))

    def ids(breaches) -> list[str]:
        out: list[str] = []
        for b in breaches or []:
            rid = by_title.get(str(getattr(b, "rule", "") or "").strip())
            if rid and rid not in out:
                out.append(rid)
        return out

    row = {"跑了": bool(getattr(review, "ran", False)),
           "查了几条": int(getattr(review, "rules", 0) or 0)}
    if row["跑了"]:
        row["第一遍没守住"] = ids(getattr(review, "found", []))
        row["改完还剩"] = ids(getattr(review, "left", []))
        row["收下几处改动"] = len(getattr(review, "changed", []) or [])
        row["没收几处改动"] = len(getattr(review, "refused", []) or [])
    elif getattr(review, "error", ""):
        row["没跑成"] = str(review.error)
    return row


@dataclass
class Tally:
    carried: int = 0      # 带进提示词几次
    reviewed: int = 0     # 其中复查真跑过几次
    breached: int = 0     # 复查第一遍查出没守住几次
    left: int = 0         # 改完（或不改）之后仍没守住几次
    last: str = ""        # 最近一次带它是什么时候


@dataclass
class RuleTally:
    versions: dict[str, Tally] = field(default_factory=dict)   # 指纹 → 那一版的账
    unknown: Tally = field(default_factory=Tally)             # 2026-10-07 以前的回执：没记版本


_CACHE: dict = {}


def _log_files() -> list[Path]:
    from bll.formats.convert_log import log_path

    path = log_path()
    if path is None:
        return []
    old = path.with_name(path.stem + ".上一份" + path.suffix)
    return [p for p in (old, path) if p.is_file()]


def _read(files: list[Path]) -> dict[str, RuleTally]:
    out: dict[str, RuleTally] = {}
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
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
            if not isinstance(row, dict):
                continue
            rules = row.get("带了哪几条规则") or []
            vers = row.get("规则版本") or {}
            review = row.get("复查") if isinstance(row.get("复查"), dict) else None
            ran = bool(review and review.get("跑了"))
            breached = set(review.get("第一遍没守住") or []) if ran else set()
            left = set(review.get("改完还剩") or []) if ran else set()
            when = str(row.get("时间") or "")
            for rid in rules if isinstance(rules, list) else []:
                rid = str(rid)
                acc = out.setdefault(rid, RuleTally())
                ver = str(vers.get(rid) or "") if isinstance(vers, dict) else ""
                t = acc.versions.setdefault(ver, Tally()) if ver else acc.unknown
                t.carried += 1
                if ran:
                    t.reviewed += 1
                    t.breached += rid in breached
                    t.left += rid in left
                if when > t.last:
                    t.last = when
    return out


def load() -> dict[str, RuleTally]:
    """{规则 id: 这条规则的账}。按日志的 (大小, 改动时间) 记住，没变不重读。永不抛。"""
    try:
        files = _log_files()
        key = tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in files)
    except OSError:
        return {}
    if _CACHE.get("key") == key:
        return _CACHE["value"]
    value = _read(files)
    _CACHE["key"], _CACHE["value"] = key, value
    return value


def _part(t: Tally) -> str:
    said = f"带了 {t.carried} 次"
    if t.reviewed:
        said += f"，复查 {t.reviewed} 次里查出没守住 {t.breached} 次"
        if t.breached:
            said += f"、改完还剩 {t.left} 次"
    return said


def said_for(page, tallies: dict[str, RuleTally] | None = None, where: str = "本机") -> str:
    """一条规则的转格式账，一句话（界面上选中一条规则时摆的数据）。没带过返回空串。
    `where`：这份账是哪儿的——本机回执数的写「本机」，公司库 `rule_usage` 数的写「全公司」（`bll/rules/usage.tally`）。"""
    got = (tallies if tallies is not None else load()).get(str(getattr(page, "id", "") or ""))
    if got is None:
        return ""
    now = got.versions.get(version_of(page))
    older = Tally()
    for ver, t in got.versions.items():
        if ver != version_of(page):
            older.carried += t.carried
            older.reviewed += t.reviewed
            older.breached += t.breached
            older.left += t.left
    parts: list[str] = []
    if now is not None and now.carried:
        parts.append("这一版" + _part(now))
    if older.carried:
        parts.append("改之前的版本" + _part(older))
    if got.unknown.carried:
        parts.append("没记版本的老记录" + _part(got.unknown))
    return f"{where}转格式：" + "；".join(parts) if parts else ""
