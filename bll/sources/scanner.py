"""扫描客户资料文件夹，把里面的单据登记进 files 表。

定位（2026-08-28 用户反馈第 10 条「没地方链接客户数据库和文件夹」）：客户资料
现实里就是按文件夹放的（`D:\\客户\\山东冠鲁\\`），系统链接上之后自动认出里面
哪些是料单、哪些是合同、哪些是图纸。

四条硬口径：

1. **只读**。系统绝不往客户资料目录里写任何东西——那是客户/业务的地盘。
   要留档就复制到 `<data_root>/archive/` 下，原文件不动不删。
2. **判不出就标 unknown，不猜**（铁律 3）。把合同当料单解析会产出一堆假数据，
   比不分类糟得多。
3. **增量**。共享盘上算 sha256 要读全文件，几百兆的图纸能卡几十秒。所以先按
   `(路径, 修改时间, 大小)` 判有没有变，没变就跳过，不碰哈希。
4. **中文路径**（铁律 7）。全程用 `pathlib.Path` 不拼字符串，读文件显式 encoding。

扫描本身是纯 bll（无 Qt）；界面那边包一层 QThread——共享盘首扫可能几十秒到
几分钟，绝不能卡住界面。
"""

from __future__ import annotations

import fnmatch
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_sources_config
from bll.parsers.registry import detect_format

#: 兜底口径（config/sources.yaml 缺失或缺键时用）。数值都放 config，这里只是不让程序崩。
_FALLBACK = {
    "max_depth": 6,
    "max_files": 5000,
    "hash_limit_mb": 200,
    "skip_dirs": (".git", "__pycache__", "node_modules",
                  "$RECYCLE.BIN", "System Volume Information"),
    "skip_patterns": ("~$*", ".~lock.*", "*.tmp", "Thumbs.db", ".DS_Store"),
}


@dataclass
class ScanItem:
    """扫到的一个文件。"""

    path: str
    fmt: str                    # detect_format 的结果
    doc_kind: str               # 语义分类：contract/material_list/…/unknown
    size_bytes: int
    mtime: float
    #: 相对资料源根目录的路径（显示用，避免整条盘符路径刷屏）
    rel_path: str = ""
    #: 库里已有同路径同 mtime 同大小的登记 → 本次跳过
    unchanged: bool = False


@dataclass
class ScanResult:
    source_id: int | None
    root: str
    items: list[ScanItem] = field(default_factory=list)
    #: 因为深度/数量上限被截断时，这里写清截断了多少——**绝不静默截断**
    truncated: str = ""
    #: 读不了的目录（权限、断网），如实列出
    unreadable: list[str] = field(default_factory=list)

    @property
    def new_items(self) -> list[ScanItem]:
        return [i for i in self.items if not i.unchanged]

    def summary_text(self) -> str:
        """一句中文人话。"""
        if not self.items:
            base = "这个文件夹里没有找到可识别的单据。"
        else:
            fresh = len(self.new_items)
            by_kind: dict[str, int] = {}
            for it in self.new_items:
                by_kind[it.doc_kind] = by_kind.get(it.doc_kind, 0) + 1
            detail = "、".join(
                f"{_KIND_ZH.get(k, k)} {n} 份" for k, n in sorted(by_kind.items())) or "无"
            base = (f"扫到 {len(self.items)} 个文件，其中 {fresh} 个是新的或有改动"
                    f"（{detail}）。")
        if self.truncated:
            base += self.truncated
        if self.unreadable:
            base += f" 有 {len(self.unreadable)} 个目录读不了（权限或网络），已跳过。"
        return base


_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单", "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "unknown": "未分类",
}


def _cfg() -> dict:
    try:
        return load_sources_config() or {}
    except Exception:  # noqa: BLE001 - 配置坏了就用兜底，不让扫描整个瘫掉
        return {}


def _scan_cfg(key: str):
    return (_cfg().get("scan") or {}).get(key, _FALLBACK[key])


def classify_doc_kind(name: str, cfg: dict | None = None) -> str:
    """按文件名判文档语义。判不出返回 "unknown"——**不猜**（铁律 3）。"""
    table = (cfg or _cfg()).get("doc_kinds") or {}
    for kind, words in table.items():
        for word in words or ():
            if str(word) and str(word) in name:
                return str(kind)
    return "unknown"


def can_auto_parse(fmt: str, cfg: dict | None = None) -> bool:
    """这个格式允不允许自动解析入库。

    视觉识别件（pdf_scan/image）在 config 里恒为 false——2026-08-27 实测
    qwen-vl 会编造不存在的公司名，绝不能让它的产物自动落库（见 CLAUDE.md）。
    """
    table = (cfg or _cfg()).get("auto_parse") or {}
    return bool(table.get(fmt, False))


def _should_skip_dir(name: str, skip_dirs) -> bool:
    return name in set(skip_dirs)


def _should_skip_file(name: str, patterns) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def scan_folder(
    root: str | Path,
    *,
    conn: sqlite3.Connection | None = None,
    source_id: int | None = None,
    should_stop=None,
) -> ScanResult:
    """递归扫一个文件夹。`conn` 给了就顺带判增量（哪些是新的/改过的）。

    `should_stop` 是个返回 bool 的可调用（界面的「停止」按钮接这里），
    中途停下时如实写进 truncated，不假装扫完了。
    """
    root_path = Path(root)
    cfg = _cfg()
    scan = cfg.get("scan") or {}
    max_depth = int(scan.get("max_depth", _FALLBACK["max_depth"]))
    max_files = int(scan.get("max_files", _FALLBACK["max_files"]))
    skip_dirs = scan.get("skip_dirs") or _FALLBACK["skip_dirs"]
    skip_patterns = scan.get("skip_patterns") or _FALLBACK["skip_patterns"]

    result = ScanResult(source_id=source_id, root=str(root_path))
    if not root_path.is_dir():
        result.truncated = f"「{root_path}」不是一个能打开的文件夹。"
        return result

    known = _known_files(conn, root_path) if conn is not None else {}
    seen = 0
    stopped = False

    def walk(folder: Path, depth: int) -> None:
        nonlocal seen, stopped
        if stopped or depth > max_depth:
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name)
        except OSError:
            result.unreadable.append(str(folder))
            return
        for entry in entries:
            if stopped:
                return
            if should_stop is not None and should_stop():
                stopped = True
                return
            if entry.is_dir():
                if not _should_skip_dir(entry.name, skip_dirs):
                    walk(entry, depth + 1)
                continue
            if _should_skip_file(entry.name, skip_patterns):
                continue
            if seen >= max_files:
                stopped = True
                return
            item = _describe(entry, root_path, cfg, known)
            if item is not None:
                result.items.append(item)
                seen += 1

    walk(root_path, 0)

    if stopped and seen >= max_files:
        result.truncated = (
            f" 达到单次上限 {max_files} 个文件就停下了，可能还有没扫到的——"
            f"要扫全请把上限调大（config/sources.yaml 的 scan.max_files）。")
    elif stopped:
        result.truncated = " 扫描被中止，结果不完整。"
    return result


def _describe(path: Path, root: Path, cfg: dict, known: dict) -> ScanItem | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    fmt = detect_format(path)
    if fmt == "unknown" and path.suffix.lower() not in (".dxf",):
        # 认不出格式的一律不登记（客户文件夹里什么都有，别把杂物也收进来）
        return None
    if path.suffix.lower() == ".dxf":
        fmt = "dxf"

    try:
        rel = str(path.relative_to(root))
    except ValueError:
        rel = path.name

    prev = known.get(str(path))
    unchanged = bool(
        prev is not None
        and prev[0] is not None and abs(float(prev[0]) - stat.st_mtime) < 1e-6
        and prev[1] == stat.st_size)

    return ScanItem(
        path=str(path),
        fmt=fmt,
        doc_kind=classify_doc_kind(path.name, cfg),
        size_bytes=stat.st_size,
        mtime=stat.st_mtime,
        rel_path=rel,
        unchanged=unchanged,
    )


def _known_files(conn: sqlite3.Connection, root: Path) -> dict:
    """库里已登记过的 {路径: (mtime, size)}，用于判增量。"""
    rows = conn.execute(
        "SELECT src_path, mtime, size_bytes FROM files WHERE src_path LIKE ?",
        (f"{root}%",)).fetchall()
    return {r["src_path"]: (r["mtime"], r["size_bytes"]) for r in rows}
