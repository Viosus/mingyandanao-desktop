"""扫描客户资料文件夹，把里面的单据登记进 files 表。

定位（2026-08-28 用户反馈第 10 条「没地方链接客户数据库和文件夹」）：客户资料
现实里就是按文件夹放的（`D:\\客户\\山东冠鲁\\`），系统链接上之后自动认出里面
哪些是料单、哪些是合同、哪些是图纸。

四条硬口径：

1. **只读**。系统绝不往客户资料目录里写任何东西——那是客户/业务的地盘。
   要留档就复制到 `<data_root>/archive/` 下，原文件不动不删。
2. **判不出就标 unknown，不猜**（铁律 3）。把合同当料单解析会产出一堆假数据，
   比不分类糟得多。
3. **不碰哈希**。扫描不读全文件算 sha256（共享盘上几百兆的图纸能卡几十秒），
   只判格式、记大小与修改时间。原先还有一套「对着库里登记过的判增量」的模式（`conn` / `source_id`），
   只给已撤掉的资料源链接用，2026-10-04 随 D6 删了；现在唯一的调用方是核对框摊平拖进来的文件夹。
4. **中文路径**（铁律 7）。全程用 `pathlib.Path` 不拼字符串，读文件显式 encoding。

扫描本身是纯 bll（无 Qt）；界面那边包一层 QThread——共享盘首扫可能几十秒到
几分钟，绝不能卡住界面。
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_sources_config
from bll.parsers.registry import detect_format

#: 兜底口径（config/sources.yaml 缺失或缺键时用）。数值都放 config，这里只是不让程序崩。
#: `skip_patterns` 与模板 config/sources.example.yaml 逐项相同，而且**总是并进配置读出来的那一份**（见 `skip_patterns`）
_FALLBACK = {
    "max_depth": 6,
    "max_files": 5000,
    "skip_dirs": (".git", "__pycache__", "node_modules",
                  "$RECYCLE.BIN", "System Volume Information"),
    # 后四条是 CAD 自己写的（2026-11-09 武清 critic-3）：AutoCAD 每存一次图在同一个文件夹里留一份 .bak（里面也是 DWG）、
    # 自动保存的 .sv$、打开时的锁文件 .dwl / .dwl2。图纸文件夹整个放进核对框 1，.bak 当一张图纸读，同一批玻璃算两遍，
    # 报了 61 处假的「数量对不上」；出玻璃尺寸表多出一张旧版的工作表、还排在前面
    "skip_patterns": ("~$*", ".~lock.*", "*.tmp", "Thumbs.db", ".DS_Store",
                      "*.bak", "*.sv$", "*.dwl", "*.dwl2"),
}


@dataclass
class ScanItem:
    """扫到的一个文件。"""

    path: str
    fmt: str                    # detect_format 的结果（按内容判，见 bll/parsers/registry）
    doc_kind: str               # 语义分类：contract/material_list/…/unknown
    size_bytes: int
    mtime: float
    #: 相对扫描根目录的路径（显示用，避免整条盘符路径刷屏）
    rel_path: str = ""


@dataclass
class ScanResult:
    root: str
    items: list[ScanItem] = field(default_factory=list)
    #: 因为深度/数量上限被截断时，这里写清截断了多少——**绝不静默截断**
    truncated: str = ""
    #: 读不了的目录（权限、断网），如实列出
    unreadable: list[str] = field(default_factory=list)

    def summary_text(self) -> str:
        """一句中文人话。"""
        if not self.items:
            base = "这个文件夹里没有找到可识别的单据。"
        else:
            by_kind: dict[str, int] = {}
            for it in self.items:
                by_kind[it.doc_kind] = by_kind.get(it.doc_kind, 0) + 1
            detail = "、".join(
                f"{_KIND_ZH.get(k, k)} {n} 份" for k, n in sorted(by_kind.items()))
            base = f"扫到 {len(self.items)} 个文件（{detail}）。"
        if self.truncated:
            base += self.truncated
        if self.unreadable:
            base += f" 有 {len(self.unreadable)} 个目录读不了（权限或网络），已跳过。"
        return base


_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单", "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "unknown": "未分类",
    # 五局订单包（2026-12，zr 接单侧）：表头《非集采材料批次采购计划表》与《玻璃提料单》
    "procure_plan": "批次采购计划表", "glass_takeoff": "玻璃提料单",
}


def _cfg() -> dict:
    try:
        return load_sources_config() or {}
    except Exception:  # noqa: BLE001 - 配置坏了就用兜底，不让扫描整个瘫掉
        return {}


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


def skip_patterns(cfg: dict | None = None) -> tuple[str, ...]:
    """扫文件夹时跳过的文件名模式：config/sources.yaml 的 `scan.skip_patterns`，**并上**兜底那一份（2026-11-09 武清 critic-3）。

    为什么是并、不是「配置里有就只用配置」：装机那天 `first_run_setup` 把 sources.example.yaml 整份铺成 sources.yaml，
    之后覆盖安装不碰它，而 `bll/config` 命中第一份就整份返回、不与模板合并——这一批加的 CAD 自动备份那四条
    （*.bak / *.sv$ / *.dwl / *.dwl2）在升级上来的机器上一条都读不到（同 `material-dup` 缺省严重度那个坑）。
    兜底那几条全是锁文件、临时文件、自动备份，没有一份是单据，所以配置只能往里加、去不掉它们。
    网页版核对页拖文件夹进框时，浏览器照这一份先把它们挑掉、不白传（`check/meta` 交出去，服务端照旧再挑一遍）。"""
    scan = ((cfg if cfg is not None else _cfg()).get("scan") or {})
    configured = scan.get("skip_patterns") or ()
    if isinstance(configured, str):
        configured = (configured,)
    out: list[str] = []
    for p in list(configured) + list(_FALLBACK["skip_patterns"]):
        text = str(p or "").strip()
        if text and text not in out:
            out.append(text)
    return tuple(out)


def _should_skip_file(name: str, patterns) -> bool:
    # 不分大小写（2026-11-09）：Windows 上 fnmatch 本来就不分，网页版服务器在 Linux 上分——「X.BAK」两边要一样
    folded = str(name).casefold()
    return any(fnmatch.fnmatchcase(folded, str(p).casefold()) for p in patterns)


def scan_folder(
    root: str | Path,
    *,
    should_stop=None,
) -> ScanResult:
    """递归扫一个文件夹。

    `should_stop` 是个返回 bool 的可调用（界面的「停止」按钮接这里），
    中途停下时如实写进 truncated，不假装扫完了。
    """
    root_path = Path(root)
    cfg = _cfg()
    scan = cfg.get("scan") or {}
    max_depth = int(scan.get("max_depth", _FALLBACK["max_depth"]))
    max_files = int(scan.get("max_files", _FALLBACK["max_files"]))
    skip_dirs = scan.get("skip_dirs") or _FALLBACK["skip_dirs"]
    skip_names = skip_patterns(cfg)

    result = ScanResult(root=str(root_path))
    if not root_path.is_dir():
        result.truncated = f"「{root_path}」不是一个能打开的文件夹。"
        return result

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
            if _should_skip_file(entry.name, skip_names):
                continue
            if seen >= max_files:
                stopped = True
                return
            item = _describe(entry, root_path, cfg)
            if item is not None:
                result.items.append(item)
                seen += 1

    walk(root_path, 0)

    if stopped and seen >= max_files:
        # 2026-10-15 用户「检查所有页面上的提醒文字，全删」：后半句「可能还有没扫到的——要扫全请把上限调大
        # （config/sources.yaml 的 scan.max_files）」是下一步，删了；停在上限这个结果照说（上限是哪一格配的照写）
        result.truncated = (f" 达到单次上限 {max_files} 个文件（config/sources.yaml 的 scan.max_files）"
                            "就停下了。")
    elif stopped:
        result.truncated = " 扫描被中止，结果不完整。"
    return result


def scan_uploaded(entries, *, root_name: str = "") -> ScanResult:
    """浏览器交上来的一个文件夹（网页版核对框「整个文件夹都放进来…」，2026-10-26）：照 `scan_folder` 同一套口径挑。

    `entries` = [(文件夹里的相对路径, 服务器上那一份的路径)…]。浏览器给的是一份份文件（目录结构只在相对路径里），
    所以深度、跳过的目录、跳过的文件名、单次上限都按相对路径判，收不收按内容判（`_describe`，同 `scan_folder`）。"""
    cfg = _cfg()
    scan = cfg.get("scan") or {}
    max_depth = int(scan.get("max_depth", _FALLBACK["max_depth"]))
    max_files = int(scan.get("max_files", _FALLBACK["max_files"]))
    skip_dirs = scan.get("skip_dirs") or _FALLBACK["skip_dirs"]
    skip_names = skip_patterns(cfg)
    result = ScanResult(root=str(root_name or ""))
    seen = 0
    stopped = False
    for rel, path in sorted(((str(r).replace("\\", "/"), Path(p)) for r, p in entries or []), key=lambda e: e[0]):
        parts = [s for s in rel.split("/") if s]
        dirs, name = parts[:-1], (parts[-1] if parts else Path(path).name)
        if len(dirs) > max_depth or any(_should_skip_dir(d, skip_dirs) for d in dirs):
            continue
        if _should_skip_file(name, skip_names):
            continue
        if seen >= max_files:
            stopped = True
            break
        item = _describe(Path(path), Path(path).parent, cfg)
        if item is not None:
            item.rel_path = rel
            result.items.append(item)
            seen += 1
    if stopped:
        result.truncated = (f" 达到单次上限 {max_files} 个文件（config/sources.yaml 的 scan.max_files）"
                            "就停下了。")
    return result


#: 文件夹扫描不收的几档（见 `_describe`）
_NOT_DOCUMENTS = ("unknown", "text", "csv")
#: 文件夹扫描收的图片只有这两种（老判据只认 JPEG / PNG）
_SCAN_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG")
#: 网页表格只收名字叫这几个的（老判据同样只认这两个后缀）
_SCAN_HTML_SUFFIXES = (".xls", ".xlsx")


def _kept_like_before(path: Path, fmt: str) -> bool:
    """判据换成 sniff 之后多认出来的两类，文件夹扫描仍按老口径不收（2026-10-04 复核）：

    - GIF / TIFF / BMP / WEBP 图片：核对框里每一张都要交给视觉模型抄一遍，
      客户文件夹里的截图、图标、扫描小样一收进来就是一串模型调用；
    - 不叫 .xls / .xlsx 的网页（存下来的网页、帮助页）：不是单据。
    """
    if fmt == "image":
        try:
            with open(path, "rb") as fh:
                head = fh.read(4)
        except OSError:
            return False
        return head.startswith(_SCAN_IMAGE_MAGIC)
    if fmt == "xls_html":
        return path.suffix.lower() in _SCAN_HTML_SUFFIXES
    return True


def _describe(path: Path, root: Path, cfg: dict) -> ScanItem | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    fmt = detect_format(path)
    if fmt in _NOT_DOCUMENTS:
        # 认不出格式的一律不登记（客户文件夹里什么都有，别把杂物也收进来）。
        # 纯文本与 CSV 也算杂物：老判据对它们本来就判 unknown（说明.txt、导出日志这类），
        # 2026-10-04 判据换成 sniff 之后它们有了名字，收不收的口径不变。
        # DXF 不再靠 `.dxf` 后缀补丁：sniff 认组码结构，二进制 DXF 认抬头（没后缀的也认得出）
        return None
    if not _kept_like_before(path, fmt):
        return None

    try:
        rel = str(path.relative_to(root))
    except ValueError:
        rel = path.name

    return ScanItem(
        path=str(path),
        fmt=fmt,
        doc_kind=classify_doc_kind(path.name, cfg),
        size_bytes=stat.st_size,
        mtime=stat.st_mtime,
        rel_path=rel,
    )

