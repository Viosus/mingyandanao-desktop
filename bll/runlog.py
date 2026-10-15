"""运行记录：装出来的程序把「只进日志」的那些话真的写下来（2026-10-14，1.0 实战测试版前查缺补漏）。

由来
----
全仓有上百处「异常类名 / 原文只进日志，给人看的是中文」（铁律 6）——`print(..., file=sys.stderr)`、
`logging.getLogger(...).warning(...)`。可装出来的 exe 是 `console=False`：`sys.stderr` / `sys.stdout` 都是
None，`print` 静默丢掉，`logging` 没有 handler、最后那一道也写到 None 上。也就是说**「只进日志」在厂里机器上
等于哪儿都没进**（0.9.0 放行审 ⑦、doc 20 记的「装出来的程序没有日志文件」）。实战测试版要能查现场的毛病，
这一份是必需的。

做的事（`install`，只在 main.py 真正启动那条路上调；自检、截图、测试都不调）
----------------------------------------------------------------------------
- `<data_root>/logs/运行记录.log`，追加写、行缓冲；每一行前面接北京时间（`bll.clock`）；
- `sys.stderr` / `sys.stdout` 换成「先写文件、原来那个流在就再写一份」（源码运行时控制台照样看得到）；
- `logging` 根记录器接到同一份文件上，级别 WARNING（httpx 在 INFO 级记每次请求的网址，不要它）；
- 没接住的异常（`sys.excepthook`，PySide 槽里抛的也走它；`threading.excepthook`）连堆栈写进去；
- 超过 `app.yaml` 的 `log.max_mb`（缺省 5）就把老的改名 `运行记录.1.log` 留一份，再往前的删掉。

**不写什么**：这一层不加任何新的记录点，只是把已有的那些落到盘上——已有的打印口径是只记类名、原文、
模型名与耗时，不记密钥、口令、令牌（`tests/test_runlog.py` 扫着 print / logging 里不许出现这几个词）。
写不下去（目录建不了、盘满、文件被占）就算了：**记日志这一步绝不能成为第二个故障点**，原来的流照常用。
"""
from __future__ import annotations

import io
import logging
import sys
import threading
import traceback
from pathlib import Path

#: 代码层缺省（`config/app.example.yaml` 的 `log` 段同值；升级机器的 app.yaml 没有这一段）
DEFAULTS = {"max_mb": 5}
FILE_NAME = "运行记录.log"
OLD_NAME = "运行记录.1.log"

_installed: "_Tee | None" = None
_lock = threading.Lock()


def _now() -> str:
    try:
        from bll.clock import now_str

        return now_str()
    except Exception:  # noqa: BLE001 - 取不到北京时间也照写
        return ""


class _Tee(io.TextIOBase):
    """文件 + 原来那个流。行首接时间；写文件出错就停写文件，绝不抛。"""

    def __init__(self, fh, tag: str, original=None) -> None:
        super().__init__()
        self._fh = fh
        self._tag = tag
        self._orig = original
        self._at_line_start = True

    # io.TextIOBase 的几个口子（print / logging.StreamHandler 用得到的就这几个）
    def writable(self) -> bool:  # noqa: D102
        return True

    @property
    def encoding(self):  # noqa: D102
        return "utf-8"

    def write(self, text) -> int:  # noqa: D102
        text = "" if text is None else str(text)
        if self._orig is not None:
            try:
                self._orig.write(text)
            except Exception:  # noqa: BLE001 - 控制台写不出（编码、关了）不影响记文件
                pass
        fh = self._fh
        if fh is not None and text:
            try:
                with _lock:
                    out = []
                    for piece in text.splitlines(keepends=True):
                        if self._at_line_start:
                            out.append(f"{_now()} [{self._tag}] ")
                        out.append(piece)
                        self._at_line_start = piece.endswith(("\n", "\r"))
                    fh.write("".join(out))
                    fh.flush()
            except Exception:  # noqa: BLE001 - 盘满 / 文件被占：停写文件
                self._fh = None
        return len(text)

    def flush(self) -> None:  # noqa: D102
        for s in (self._orig, self._fh):
            try:
                if s is not None:
                    s.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self) -> bool:  # noqa: D102
        try:
            return bool(self._orig is not None and self._orig.isatty())
        except Exception:  # noqa: BLE001
            return False


def max_bytes(cfg: dict | None = None) -> int:
    """`app.yaml` 的 `log.max_mb`（越界、写坏都退回缺省）。"""
    if cfg is None:
        try:
            from bll.config import load_app_config

            cfg = load_app_config() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    sect = cfg.get("log") if isinstance(cfg, dict) else None
    raw = (sect or {}).get("max_mb", DEFAULTS["max_mb"]) if isinstance(sect, dict) else DEFAULTS["max_mb"]
    try:
        mb = float(raw)
    except (TypeError, ValueError):
        mb = float(DEFAULTS["max_mb"])
    if not (0.1 <= mb <= 200):          # 也挡住 .nan / .inf
        mb = float(DEFAULTS["max_mb"])
    return int(mb * 1024 * 1024)


def log_dir() -> Path:
    from bll.config import data_path

    return Path(data_path("logs"))


def _rotate(path: Path, limit: int) -> None:
    try:
        if path.is_file() and path.stat().st_size > limit:
            old = path.with_name(OLD_NAME)
            if old.exists():
                old.unlink()
            path.rename(old)
    except OSError:
        pass


def install(directory: Path | None = None, *, cfg: dict | None = None) -> Path | None:
    """接上运行记录。返回文件路径；接不上（目录建不了、文件打不开）返回 None，原来的流照用。重复调只接一次。"""
    global _installed
    if _installed is not None:
        return Path(_installed._fh.name) if _installed._fh is not None else None
    try:
        directory = Path(directory) if directory is not None else log_dir()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / FILE_NAME
        _rotate(path, max_bytes(cfg))
        fh = open(path, "a", encoding="utf-8", errors="replace", newline="")  # noqa: SIM115 - 进程活多久开多久
    except Exception:  # noqa: BLE001 - 记日志这一步不许拦启动
        return None
    err = _Tee(fh, "错误", sys.stderr)
    out = _Tee(fh, "信息", sys.stdout)
    sys.stderr = err
    sys.stdout = out
    _installed = err
    root = logging.getLogger()
    handler = logging.StreamHandler(err)
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    handler.setLevel(logging.WARNING)
    root.addHandler(handler)
    if root.level > logging.WARNING or root.level == logging.NOTSET:
        root.setLevel(logging.WARNING)

    prev_hook = sys.excepthook

    def _hook(etype, value, tb):
        try:
            err.write("没接住的异常：\n" + "".join(traceback.format_exception(etype, value, tb)))
        except Exception:  # noqa: BLE001
            pass
        if prev_hook is not None and prev_hook is not sys.__excepthook__:
            try:
                prev_hook(etype, value, tb)
            except Exception:  # noqa: BLE001
                pass

    sys.excepthook = _hook

    def _thread_hook(args):
        try:
            name = getattr(args.thread, "name", "")
            err.write(f"线程 {name} 里没接住的异常：\n"
                      + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        except Exception:  # noqa: BLE001
            pass

    threading.excepthook = _thread_hook
    try:
        from bll.version import APP_NAME, VERSION

        err.write(f"—— {APP_NAME} {VERSION} 启动 ——\n")
    except Exception:  # noqa: BLE001
        pass
    return path


def installed_path() -> Path | None:
    """接上了的话，那份文件在哪儿（设置页「关于」、出错时说一句用）。"""
    if _installed is None or _installed._fh is None:
        return None
    try:
        return Path(_installed._fh.name)
    except Exception:  # noqa: BLE001
        return None
