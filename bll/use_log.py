"""本机「使用记录」：这个人在应用里做了哪类事（2026-10-08）。

用户原话：「现在需要开发在不和 ai 窗口对话的时候就可以通过用户的使用日志判断用户的使用习惯，通过其做的工作
判断 ta 的画像。这个总结在后台自动做，频率不能太高，占用必须极小，花费最好能控制一下。」
这份日志就是那份「使用日志」；读它、交给模型总结的是 `bll/knowledge/profile.py`。

五条口径
--------
① **只记做了哪类事，不记内容**：去了哪一页、转了哪种格式、核对走 AI 还是模块、导入几份、导出哪种单据、
   对话里让 AI 做了哪几类事。**不记文件名、客户名、订单号、金额、用户原话、模型回答**——日志在磁盘上留很久，
   而画像只需要「这个人常干什么」。字段名单与取值都在这里收口（`_FIELDS`，值一律截短）。
② **按人记**：每一行带登录名；没登录（单机 / 未登录）不记——没有人就没有画像，记了也只是白占盘。
   同一台机器换人登录，各算各的。
③ **写不下去就算了**，绝不抛（同 `bll/ai/usage_log.py`、`bll/formats/convert_log.py`）：记日志不能成为第二个故障点。
④ 落在数据盘 `<data_root>/使用记录.log`，jsonl、utf-8-sig 追加，超过上限换一份（只留上一份）。
⑤ **一次只追加一行**，不读、不连库、不联网：它挂在切页这种热路径上，代价是一次文件追加。

纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

LOG_NAME = "使用记录.log"
MAX_BYTES = 1_500_000

#: 认得的事件与各自能带的字段（别的字段一律丢掉——内容不许混进来）
KINDS = ("page", "convert", "check", "import", "export", "chat")
_FIELDS = {
    "page": ("page",),                     # 页面名（中文）
    "convert": ("target", "option", "files"),  # 转成什么、哪种版式 / 做法（中文显示名）、几份文件
    "check": ("mode", "boxes"),            # AI / 模块、几个框有东西
    "import": ("where", "files"),          # 从哪一页导入、几份
    "export": ("doc",),                    # 导出哪种单据（中文）
    "chat": ("tools",),                    # 这一轮让 AI 做了哪几类事（工具的中文名）
}
_TEXT_MAX = 24
_LIST_MAX = 8


def log_path() -> Path | None:
    """日志写到哪儿。取不到数据盘就返回 None（不记，也不报错）。"""
    try:
        from bll.config import data_root

        root = data_root()
        return root / LOG_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001 - 配置坏了就不记
        return None


def _owner() -> str:
    try:
        from bll.knowledge.sources import current_owner_name

        return current_owner_name()
    except Exception:  # noqa: BLE001
        return ""


def _clean(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return max(0, min(int(value), 100000))
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            s = str(v or "").strip()[:_TEXT_MAX]
            if s and s not in out:
                out.append(s)
            if len(out) >= _LIST_MAX:
                break
        return out
    return str(value or "").strip()[:_TEXT_MAX]


def _rotate(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            old = path.with_name(path.stem + ".上一份" + path.suffix)
            old.unlink(missing_ok=True)
            path.rename(old)
    except OSError:
        pass


def record(kind: str, **fields) -> bool:
    """记一行。返回记没记下（**绝不抛**）。认不得的 kind、没登录、取不到数据盘都不记。"""
    try:
        if kind not in _FIELDS:
            return False
        owner = _owner()
        if not owner:
            return False
        path = log_path()
        if path is None:
            return False
        from bll import clock

        row = {"时间": clock.now_str(), "人": owner, "事": kind}
        for key in _FIELDS[kind]:
            if key in fields and fields[key] not in (None, "", []):
                row[key] = _clean(fields[key])
        _rotate(path)
        with open(path, "a", encoding="utf-8-sig", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[use_log] 记不下来（不影响本次）: {exc!r}", file=sys.stderr, flush=True)
        return False


def read_rows(owner: str, *, since: str = "") -> list[dict]:
    """读回这个人的记录（`since` 是 `YYYY-MM-DD HH:MM:SS`，只要晚于它的）。读不出就是空表，不抛。

    只读本份与「上一份」两个文件（合起来最多约 3MB），坏行跳过。"""
    path = log_path()
    if path is None or not owner:
        return []
    out: list[dict] = []
    for p in (path.with_name(path.stem + ".上一份" + path.suffix), path):
        try:
            if not p.is_file():
                continue
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    line = line.strip().lstrip("﻿")
                    if not line or owner not in line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(row, dict) or row.get("人") != owner:
                        continue
                    if since and str(row.get("时间") or "") <= since:
                        continue
                    out.append(row)
        except OSError:
            continue
    return out
