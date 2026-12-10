"""DWG 读写双通道适配器：ODA File Converter CLI（oda）＋ 本机 CAD 的 COM 自动化（com）。

2026-10-22 起还有第三条：LibreDWG 读图通道（libredwg，只读，Win7 安装包随包带），见 `bll/dwg/libredwg.py`；
本模块只在 `get_channel` / `auto_channel` 里挑它（ODA 不在时）。

定位：
- 上层（读图、编号图生成、AI 工具、设置页）只认 `DwgChannel` 这一个接口，换通道不改调用方；
  ezdxf 只会 DXF，DWG 的进出全靠本模块把 DWG↔DXF 摆渡过去。
- 两条通道互为兜底：ODA 不需要装 CAD、批量快；COM 依赖本机 CAD，但能直接驱动
  CAD 本体（打开/另存/后续做更复杂的图上操作）。

⚠ 验证状态（2026-08-27 开发机记录）：
  本文件的**真实转换路径在开发机上未经端到端验证**——开发机既没装 ODA File Converter，
  也没装任何 CAD（已确认）。单测用 monkeypatch 打桩验证命令拼装、参数、错误分支与降级逻辑；
  真机行为（ODA 的退出码与产物命名、各家 CAD 的 SaveAs 格式常量值）必须装机后现场核实，
  逐条清单见 `docs/CAD通道装机指引.md` 的「装机验收清单」。

口径与踩坑：
- ODAFileConverter 是**按目录批量转**的，没有单文件模式。官方命令行：
      ODAFileConverter <输入目录> <输出目录> <输出版本> <输出类型> <递归0|1> <审核0|1> [文件过滤]
  所以本模块每次转换都：建临时目录 → 拷入源文件 → 转换 → 把产物取回目标路径 → 清临时目录。
- 中文路径（铁律 7）：临时目录默认落在系统 %TEMP%。若本机用户名是中文、ODA 因此转换失败，
  在 config/dwg.yaml 加 `oda_temp_root` 指一个纯英文目录即可，不用改代码。
- COM 的 SaveAs 格式常量（acSaveAsType）取值随 CAD 厂商与版本而变。本模块内置表明确标注
  「待现场核实」，并允许 config 覆盖——**绝不把不确定的数值当真值静默写文件**（铁律 3）。
- COM 释放：只 Quit「我们自己拉起来的」CAD 进程；若是蹭运营已经开着的 CAD，
  只关我们打开的那份文档，绝不替人家 Quit（会关掉人家没存的图）。
- 报错说人话（铁律 6）：异常类名、命令行、stderr 只 print 进日志；
  抛给上层的 `DwgChannelError.args[0]` 是可以直接贴到界面上的中文。
- 限值不硬编码（铁律 4）：超时秒数、临时目录、SaveAs 常量、ProgID 全部现读 config。
  config/dwg.example.yaml 目前只有 channel / oda_converter_path / com.vendor / com.visible /
  dxf_version，本模块新用到的键都带合理缺省（见 `_DEFAULTS`），建议补进模板的写法见装机指引。
"""

from __future__ import annotations

import abc
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bll import tempdirs
from bll.config import load_dwg_config

__all__ = [
    "DwgChannelError",
    "DwgStopped",
    "DwgChannel",
    "OdaChannel",
    "ComChannel",
    "NullChannel",
    "get_channel",
    "auto_channel",
    "find_oda_converter",
]


class DwgChannelError(Exception):
    """CAD 通道不可用或转换失败。args[0] 是可直接展示给用户的中文人话。"""


class DwgStopped(DwgChannelError):
    """人按了「停止」，转换器进程已经杀掉（2026-10-04）。临时目录照常清掉，缓存里什么都不留。"""

    def __init__(self, message: str = "已停下，这一次没有转。") -> None:
        super().__init__(message)


# ---------- 缺省值（config/dwg.yaml 里没配就用这些；改配置即生效，不改代码） ----------

_DEFAULTS = {
    "oda_timeout_s": 120.0,      # 单个文件转换上限（秒）；大图纸可在 config 调大
    "oda_audit": 0,              # ODA 的「审核并修复」开关：0 关 1 开（开了更慢但能救坏图）
    "oda_temp_root": "",         # 空=系统临时目录；中文用户名下出问题时指一个纯英文目录
    "dxf_version": "ACAD2018",
    "com_vendor": "autocad",
    "com_visible": False,
}

# ODA File Converter 认的输出版本号（以转换器界面上的下拉框为准；装机后请核对一遍）。
_ODA_VERSIONS = (
    "ACAD9", "ACAD10", "ACAD12", "ACAD13", "ACAD14",
    "ACAD2000", "ACAD2004", "ACAD2007", "ACAD2010", "ACAD2013", "ACAD2018",
)

# COM 通道的 ProgID：vendor → 依次尝试的候选（浩辰历史上两种都出现过）。
_VENDOR_PROGIDS = {
    "autocad": ("AutoCAD.Application",),
    "zwcad": ("ZWCAD.Application",),
    "gcad": ("GstarCAD.Application", "GCAD.Application"),
}
_VENDOR_LABELS = {"autocad": "AutoCAD", "zwcad": "中望 CAD", "gcad": "浩辰 CAD"}

# ⚠ 待现场核实：以下是 AutoCAD ActiveX `acSaveAsType` 枚举的公开取值，
# 开发机没有 CAD，**无法验证**；中望/浩辰虽然号称兼容 AutoCAD 的 COM 接口，
# 但格式代号未必逐一对齐。装机后请按 docs/CAD通道装机指引.md 的办法核实实际代号，
# 核实结果写进 config/dwg.yaml 的 com.saveas_type（配置优先级高于本表）。
# 键 = (输出版本, "dxf"|"dwg")
_ACAD_SAVEAS_FALLBACK = {
    ("ACAD2000", "dwg"): 12, ("ACAD2000", "dxf"): 13,
    ("ACAD2004", "dwg"): 24, ("ACAD2004", "dxf"): 25,
    ("ACAD2007", "dwg"): 36, ("ACAD2007", "dxf"): 37,
    ("ACAD2010", "dwg"): 48, ("ACAD2010", "dxf"): 49,
    ("ACAD2013", "dwg"): 60, ("ACAD2013", "dxf"): 61,
    ("ACAD2018", "dwg"): 64, ("ACAD2018", "dxf"): 65,
}

#: 2026-09-28 铁律 12：通道这一族的话只说结果与原因（缺什么、哪一格填错了），
#: 不再接「到设置页…」「请安装…」「pip install…」「详见装机指引（docs/CAD通道装机指引.md）」这类下一步。
_NO_CHANNEL_HINT = "本机还没有可用的 CAD 通道，图纸暂时读写不了。"


def _log(msg: str) -> None:
    """技术细节只进日志：命令行、退出码、异常类名一律走这里，不给用户看。"""
    print(f"[dwg] {msg}", file=sys.stderr, flush=True)


# ---------- 自动查找 ODA File Converter ----------
#
# 2026-09-08 用户「CAD 的链接通道没有打通」查明：源码树里的 config/dwg.yaml 指向出差包自带的转换器，
# 从源码跑是通的（真实编号图 DWG 35 秒转成功）；但安装包只带 dwg.example.yaml（占位 TODO），
# 数据盘 config/ 里也没有 dwg.yaml，装好的程序永远是「还没有填路径」。转换器装在默认位置还要
# 人手改 yaml 才认，这一步没人做。现在：配置没填或路径失效时，按下面的位置自动找；找到就用，
# 并在设置页「CAD 通道」里显示是从哪找到的。

_ODA_EXE = "ODAFileConverter.exe" if os.name == "nt" else "ODAFileConverter"


def _search_roots() -> list[Path]:
    """候选目录（按优先级）：Program Files\\ODA\\<版本>\\ → 程序旁 toolchain/ → 数据盘 tools/。

    2026-11-09 安全评估第二期 B10：原先数据盘 tools/ 排第一。数据盘根在 D 盘这类非系统盘上，缺省谁登录 Windows 都写得进，
    往那里放一个同名的 exe，同一台电脑上下一个转图纸的人就替它跑了；Program Files 只有管理员写得进，排到前面。
    数据盘那一处留着垫底（只有手工拷了一份、没装 ODA 的电脑才用到它）。
    """
    roots: list[Path] = []
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        value = os.environ.get(env)
        if value:
            roots.append(Path(value) / "ODA")
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
    else:
        app_dir = Path(__file__).resolve().parents[2]
    roots += [app_dir / "toolchain", app_dir.parent / "toolchain", app_dir / "tools"]
    try:
        from bll.config import user_config_dir

        roots.append(user_config_dir().parent / "tools")           # <data_root>/tools/ODAFileConverter/
    except Exception:  # noqa: BLE001 - 配置读不到也不影响前面的候选
        pass
    return roots


#: 不在 Program Files / 安装目录下的转换器要过 Windows 的签名检查才用（见 `exe_trusted`）。测试会话关掉（conftest）
SIGNATURE_CHECK = True
_SIGNATURE_SEEN: dict = {}


def _trusted_dirs() -> list[Path]:
    """只有管理员写得进的地方：Program Files 那几处、程序自己的安装目录。"""
    dirs = [Path(v) for v in (os.environ.get(e) for e in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")) if v]
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)
    else:
        dirs.append(Path(__file__).resolve().parents[2])
    return dirs


def exe_trusted(exe: str) -> bool:
    """这个转换器能不能跑（2026-11-09 安全评估第二期 B10，复核后加）。

    数据盘根谁登录 Windows 都写得进：只改搜索顺序挡不住——往数据盘的 config/dwg.yaml 写一行 `oda_converter_path`
    指向自己放的 exe，照样替下一个转图纸的人跑。所以 Program Files 与安装目录以外的，要 Windows 验得过 Open Design Alliance
    的数字签名（`oda_install.verify_signature`，一键安装验安装包用的同一个；真 ODAFileConverter.exe 是签过的）。
    按 (路径, 大小, 改动时间) 记住结果，一个进程里同一份只验一次。只管 Windows（别的系统上文件系统由管理员管）。
    """
    if os.name != "nt" or not SIGNATURE_CHECK:
        return True
    try:
        path = Path(exe).resolve()
        st = path.stat()
    except OSError:
        return False
    for base in _trusted_dirs():
        try:
            path.relative_to(base.resolve())
            return True
        except (ValueError, OSError):
            continue
    key = (str(path).lower(), st.st_size, st.st_mtime)
    if key not in _SIGNATURE_SEEN:
        from bll.dwg import oda_install

        ok, why = oda_install.verify_signature(path)
        if not ok:
            _log(f"转换器不在 Program Files 下、也没验过 ODA 的签名，不用它：{path}（{why}）")
        _SIGNATURE_SEEN[key] = ok
    return _SIGNATURE_SEEN[key]


def find_oda_converter(extra_roots=()) -> str:
    """在常见位置找转换器；找到返回 exe 完整路径，找不到返回空串。

    每个候选目录：先看目录下直接有没有 exe，再看它的子目录（ODA 默认装在
    `Program Files\\ODA\\ODAFileConverter 27.1.0\\`，多版本时取名字排序最靠后的那个）。
    """
    seen: set[str] = set()
    for root in [*extra_roots, *_search_roots()]:
        try:
            root = Path(root)
            key = str(root).lower()
            if key in seen or not root.is_dir():
                continue
            seen.add(key)
            direct = root / _ODA_EXE
            if direct.is_file():
                return str(direct)
            subs = sorted((p for p in root.iterdir() if p.is_dir()),
                          key=lambda p: p.name.lower(), reverse=True)
            for sub in subs:
                for cand in (sub / _ODA_EXE, sub / "ODAFileConverter" / _ODA_EXE):
                    if cand.is_file():
                        return str(cand)
        except OSError:
            continue
    return ""


def _is_placeholder(value: str) -> bool:
    """配置模板里的占位（TODO(plant)）视同没填。"""
    text = str(value or "").strip()
    return not text or text.upper().startswith("TODO")


def _as_float(value, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if num > 0 else default


def _dxf_version(cfg: dict) -> str:
    """配置的输出版本；不认的版本号当场拦下（写错了 ODA 会静默不产出，很难查）。"""
    version = str(cfg.get("dxf_version") or _DEFAULTS["dxf_version"]).strip().upper()
    if version not in _ODA_VERSIONS:
        raise DwgChannelError(
            f"config/dwg.yaml 里的输出版本「{version}」不认识，可选的是："
            + "、".join(_ODA_VERSIONS)
            + "。"
        )
    return version


# ---------- 统一接口 ----------

class DwgChannel(abc.ABC):
    """DWG 摆渡通道的统一接口。实现方只需保证「报错是中文人话」。"""

    name = ""          # 写进 DrawingDoc.channel 的标识：oda / com / none
    label = ""         # 给界面看的中文名

    @abc.abstractmethod
    def available(self) -> tuple[bool, str]:
        """(是否可用, 不可用时的中文原因)。可用时原因为空串。本方法不得抛异常。"""

    @abc.abstractmethod
    def dwg_to_dxf(self, dwg_path: str, out_dxf: str) -> str:
        """DWG → DXF，返回实际产出的 DXF 路径。失败抛 DwgChannelError。"""

    @abc.abstractmethod
    def dxf_to_dwg(self, dxf_path: str, out_dwg: str) -> str:
        """DXF → DWG，返回实际产出的 DWG 路径。失败抛 DwgChannelError。"""

    def require(self) -> None:
        """不可用就把中文原因抛出去（各实现的转换入口第一句都调它）。"""
        ok, why = self.available()
        if not ok:
            raise DwgChannelError(why)


# ---------- 通道一：ODA File Converter ----------

class OdaChannel(DwgChannel):
    """调 ODA File Converter 命令行做 DWG↔DXF。不需要本机装 CAD。

    转换器是按目录批量转的，本类每次都起一个临时目录来装单个文件，转完取回、清理。
    """

    name = "oda"
    label = "ODA 转换器通道"

    def __init__(self, cfg: dict | None = None) -> None:
        # cfg=None 表示「每次用的时候现读 config」（铁律 4：改完即生效）
        self._cfg = cfg

    def _conf(self) -> dict:
        return self._cfg if self._cfg is not None else load_dwg_config()

    def _configured(self, cfg: dict) -> str:
        return str(cfg.get("oda_converter_path") or "").strip().strip('"')

    def resolve_exe(self, cfg: dict | None = None) -> tuple[str, str]:
        """(exe 路径, 来源)。来源：'配置' / '自动找到' / ''（没有）。

        配置填了且文件在 → 用配置；否则在常见位置自动找（config 里 `oda_auto_find: false` 可关）。
        """
        cfg = cfg if cfg is not None else self._conf()
        exe = self._configured(cfg)
        self._untrusted = ""
        if not _is_placeholder(exe):
            try:
                if Path(exe).is_file():
                    if exe_trusted(exe):
                        return exe, "配置"
                    self._untrusted = exe          # 没签名的不跑，接着在常见位置找（见 exe_trusted）
            except OSError as e:
                _log(f"检查 ODA 路径失败: {e.__class__.__name__}: {e}")
        auto = cfg.get("oda_auto_find", True)
        if auto is None or bool(auto):
            found = find_oda_converter()
            if found and exe_trusted(found):
                return found, "自动找到"
            if found:
                self._untrusted = self._untrusted or found
        return "", ""

    def _exe(self, cfg: dict) -> str:
        return self.resolve_exe(cfg)[0]

    def available(self) -> tuple[bool, str]:
        try:
            cfg = self._conf()
            configured = self._configured(cfg)
            exe, _source = self.resolve_exe(cfg)
        except Exception as e:                       # 配置文件坏了也不许抛栈上去
            _log(f"读取 dwg 配置失败: {e.__class__.__name__}: {e}")
            return False, "读不到 DWG 通道配置（config/dwg.yaml 可能格式有误）。"
        if exe:
            return True, ""
        if getattr(self, "_untrusted", ""):
            return False, f"找到的 ODA File Converter 不在程序安装目录下，也没有 ODA 的数字签名，没用它：{self._untrusted}"
        if _is_placeholder(configured):
            return False, ("还没有找到 ODA File Converter：配置里没填路径（oda_converter_path），"
                           "常见安装位置也没有它。")
        return False, f"按配置填的路径没找到 ODA File Converter：{configured}，常见安装位置也没有它。"

    # -- 对外 --

    def dwg_to_dxf(self, dwg_path: str, out_dxf: str, **opts) -> str:
        """`opts`：`audit=True` 强制开「审核并修复」、`version="ACAD2013"` 换输出版本——
        给 `service.convert_dwg_to_dxf` 在转出半截文件时重试用（2026-09-22）。"""
        return self._convert(dwg_path, out_dxf, "DXF", **opts)

    def dxf_to_dwg(self, dxf_path: str, out_dwg: str, **opts) -> str:
        return self._convert(dxf_path, out_dwg, "DWG", **opts)

    # -- 内部 --

    def _temp_base(self, cfg: dict) -> Path:
        root = str(cfg.get("oda_temp_root") or _DEFAULTS["oda_temp_root"]).strip()
        parent: str | None = None
        if not _is_placeholder(root):
            try:
                Path(root).mkdir(parents=True, exist_ok=True)
                parent = root
            except OSError as e:
                _log(f"oda_temp_root 不可用，回落系统临时目录: {e.__class__.__name__}: {e}")
        # 修好只读位那个病之前，客户电脑上每转一次只读的源图纸就留一份（2026-11-09），升级之后第一次转换时收掉
        tempdirs.prune("erpf_oda_", 24 * 3600, parent=parent)
        try:
            return Path(tempfile.mkdtemp(prefix="erpf_oda_", dir=parent))
        except OSError as e:
            _log(f"建临时目录失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError(
                "建不了临时工作目录（磁盘可能满了或没有写入权限），转换没能开始。"
            ) from e

    def _convert(self, src_path: str, out_path: str, out_type: str, *,
                 audit: bool | None = None, version: str | None = None,
                 should_stop=None) -> str:
        self.require()
        cfg = self._conf()
        exe = self._exe(cfg)
        version = _dxf_version({"dxf_version": version} if version else cfg)
        timeout_s = _as_float(cfg.get("oda_timeout_s"), _DEFAULTS["oda_timeout_s"])
        audit_on = cfg.get("oda_audit", _DEFAULTS["oda_audit"]) if audit is None else audit
        audit = "1" if audit_on else "0"

        src = Path(src_path)
        if not src.is_file():
            raise DwgChannelError(f"要转换的图纸文件不在了：{src}。")
        out = Path(out_path)

        base = self._temp_base(cfg)
        in_dir = base / "in"
        out_dir = base / "out"
        try:
            in_dir.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)
            try:
                # 只拷内容不拷属性（2026-11-09）：copy2 把源文件的只读位一起拷过来，Windows 上
                # 下面那句 rmtree 删不掉只读文件又被 ignore_errors 吞掉——源图纸只读时每转一次
                # 就在临时目录里留一份整张 DWG（开发机攒了 383 份、2.9 GB）。
                shutil.copyfile(str(src), str(in_dir / src.name))
            except OSError as e:
                _log(f"拷贝源文件到临时目录失败: {e.__class__.__name__}: {e}")
                raise DwgChannelError(
                    f"读不了这份图纸：{src.name}（文件可能正被 CAD 占用，或没有读取权限）。"
                ) from e

            # 输入过滤按源文件的真实后缀走，避免转换器把目录里的其它文件也扫进来
            src_ext = src.suffix.upper() or (".DWG" if out_type == "DXF" else ".DXF")
            argv = [
                exe,
                str(in_dir),        # 输入目录
                str(out_dir),       # 输出目录
                version,            # 输出版本，如 ACAD2018
                out_type,           # 输出类型 DXF / DWG
                "0",                # 递归子目录：临时目录是我们自己建的，恒定 0
                audit,              # 审核并修复
                f"*{src_ext}",      # 文件过滤
            ]
            self._run(argv, timeout_s, src, should_stop=should_stop)
            produced = self._pick_product(out_dir, src.stem, out_type)
            if produced is None:
                self._log_oda_report(out_dir)
                raise DwgChannelError(
                    f"转换器没能转出结果：{src.name}。"
                    "这份图纸可能已损坏，或版本太新转换器还不认。"
                )
            delivered = self._deliver(produced, out)
            # 转换器的错误报告（`<产物>.err`）随产物一起留下：有产物不等于转全了
            # ——2026-09-22 实见「General modeling failure AcDbRegion」×N 外加一份半截 DXF，退出码 0。
            self._deliver_report(out_dir, out, audit=audit, version=version)
            return delivered
        finally:
            shutil.rmtree(str(base), ignore_errors=True)

    @staticmethod
    def report_path(out: Path) -> Path:
        """转换器错误报告落在产物旁边的位置：`<产物>.err.txt`。"""
        return out.with_name(out.name + ".err.txt")

    @classmethod
    def _deliver_report(cls, out_dir: Path, out: Path, *, audit: str, version: str) -> None:
        """把 ODA 留在输出目录里的报告（*.err / *.txt / *.log）抄到产物旁边；这次没报告就把旧的删掉。

        第一行写这次用的参数（`# audit=1 version=ACAD2018`），读图那一侧据此说人话
        （`service.conversion_notes`）。报告只是记录，写不出来不影响转换本身。
        """
        target = cls.report_path(out)
        chunks: list[str] = []
        try:
            for p in sorted(out_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in (".txt", ".err", ".log"):
                    chunks.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            chunks = []
        try:
            if chunks:
                target.write_text(f"# audit={audit} version={version}\n" + "\n".join(chunks),
                                  encoding="utf-8")
            elif target.exists():
                target.unlink()
        except OSError as e:
            _log(f"写转换报告失败: {e.__class__.__name__}: {e}")

    def _run(self, argv: list[str], timeout_s: float, src: Path, *, should_stop=None) -> None:
        """跑转换器。命令行/退出码/stderr 只进日志，抛出去的全是中文人话。

        **不把我们自己的 Qt 环境变量传给它**（2026-09-22 实测）：ODA File Converter 本身是个
        Qt 程序，继承了 `QT_QPA_PLATFORM=offscreen`（`main.py --selftest` 与离屏测试会设）
        就当场崩（退出码 0xC0000409），界面上看到的是「转换器没能正常完成」外加一句「配好 CAD 通道」，
        而通道明明是通的。凡 `QT_` 打头的一律剥掉，转换器按自己的缺省起。
        """
        _log(f"ODA 命令: {argv}")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("QT_")}
        if should_stop is not None:
            # 人能按「停止」的那几条路（整理页图纸转 PDF / 图片）：用 Popen 每 0.25 秒看一眼，
            # 按了就杀掉转换器（2026-10-04）。没给 should_stop 的照旧走 subprocess.run，行为一字不变。
            self._run_stoppable(argv, timeout_s, src, env, should_stop)
            return
        kwargs: dict = {"capture_output": True, "timeout": timeout_s, "check": False, "env": env}
        if os.name == "nt":
            # 转换器自带界面，这里只是不让它再闪一个控制台黑窗
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(argv, **kwargs)
        except subprocess.TimeoutExpired as e:
            _log(f"ODA 超时 {timeout_s}s: {src.name}")
            raise DwgChannelError(
                f"转换这份图纸超过了 {int(timeout_s)} 秒还没完成：{src.name}。"
                "图纸可能太大，或者转换器卡住了（有时它会弹窗等人点）。"
            ) from e
        except OSError as e:
            _log(f"启动 ODA 失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError(
                "启动 ODA File Converter 没成功（转换器没装好，或 config/dwg.yaml 里填的路径不对）。"
            ) from e
        code = getattr(proc, "returncode", 0)
        if code:
            _log(f"ODA 退出码={code} stderr={_snippet(getattr(proc, 'stderr', b''))}")
            raise DwgChannelError(
                f"转换器没能正常完成这次转换（退出代码 {code}）。"
                "常见原因是图纸损坏、输出目录没有写入权限，或转换器安装不完整。"
            )

    def _run_stoppable(self, argv: list[str], timeout_s: float, src: Path, env: dict,
                       should_stop) -> None:
        """同 `_run`，但转换器跑着的时候能被「停止」打断：按了就杀进程、抛 `DwgStopped`。

        产物在临时目录里，`_convert` 的 finally 照常整个删掉——停下来缓存里一个字节都不留。
        """
        import time

        kwargs: dict = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "env": env}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(argv, **kwargs)
        except OSError as e:
            _log(f"启动 ODA 失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError(
                "启动 ODA File Converter 没成功（转换器没装好，或 config/dwg.yaml 里填的路径不对）。"
            ) from e
        deadline = time.monotonic() + max(1.0, float(timeout_s))
        stderr = b""
        while True:
            try:
                _out, stderr = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                stopped = False
                try:
                    stopped = bool(should_stop())
                except Exception:  # noqa: BLE001 - 停止判据自己出错就当没按
                    stopped = False
                if stopped or time.monotonic() > deadline:
                    proc.kill()
                    try:
                        proc.communicate(timeout=10)
                    except (subprocess.TimeoutExpired, OSError):
                        pass
                    if stopped:
                        _log(f"ODA 被停止: {src.name}")
                        raise DwgStopped() from None
                    _log(f"ODA 超时 {timeout_s}s: {src.name}")
                    raise DwgChannelError(
                        f"转换这份图纸超过了 {int(timeout_s)} 秒还没完成：{src.name}。"
                        "图纸可能太大，或者转换器卡住了（有时它会弹窗等人点）。"
                    ) from None
        code = proc.returncode
        if code:
            _log(f"ODA 退出码={code} stderr={_snippet(stderr)}")
            raise DwgChannelError(
                f"转换器没能正常完成这次转换（退出代码 {code}）。"
                "常见原因是图纸损坏、输出目录没有写入权限，或转换器安装不完整。"
            )

    @staticmethod
    def _pick_product(out_dir: Path, stem: str, out_type: str) -> Path | None:
        """在输出目录里认领产物：优先同名同后缀，其次任何一个目标后缀的文件。"""
        want = "." + out_type.lower()
        try:
            files = [p for p in sorted(out_dir.iterdir()) if p.is_file()]
        except OSError:
            return None
        for p in files:
            if p.suffix.lower() == want and p.stem == stem:
                return p
        for p in files:
            if p.suffix.lower() == want:
                return p
        return None

    @staticmethod
    def _log_oda_report(out_dir: Path) -> None:
        """转换失败时 ODA 会在输出目录留错误报告，捞进日志方便排查（不给用户看）。"""
        try:
            for p in sorted(out_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in (".txt", ".err", ".log"):
                    text = p.read_text(encoding="utf-8", errors="replace")
                    _log(f"ODA 报告 {p.name}: {text[:500]}")
        except OSError:
            pass

    @staticmethod
    def _deliver(produced: Path, out: Path) -> str:
        """把临时目录里的产物挪到调用方要的位置。

        **先挪到目标同目录下的临时名，再 `os.replace` 顶上去**（2026-10-04 卡顿排查实测）：
        原先先删目标、再从 %TEMP% `shutil.move` 过去——跨盘的 move 是「复制 + 删」，
        中间有一段目标文件不存在或只写了一半；同一张 DWG 两件活同时转时，另一件正读着它，
        三轮里两轮报「存不到目标位置…被别的程序占用」（WinError 32）。同目录 `os.replace`
        是原子的：别人看到的要么是旧的完整文件，要么是新的完整文件。
        同一张图的并发由 `service.convert_dwg_to_dxf` 的逐文件锁挡住，这里只管换得干净。
        """
        import threading

        tmp = out.with_name(f".{out.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(produced), str(tmp))
            os.replace(str(tmp), str(out))
        except OSError as e:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            _log(f"取回产物失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError(
                f"转换出来了，但存不到目标位置：{out}"
                "（目录不在、没有写入权限，或文件被别的程序占用）。"
            ) from e
        return str(out)


def _snippet(raw) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")[:500]
    return str(raw or "")[:500]


# ---------- 通道二：本机 CAD 的 COM 自动化 ----------

def _import_com():
    """延迟 import pywin32：本机没装时不能让整个模块崩掉（import 失败由调用方接住）。"""
    import pythoncom                       # noqa: PLC0415
    import win32com.client as win32client  # noqa: PLC0415

    return win32client, pythoncom


def _com_error_text(exc: Exception, label: str, action: str) -> str:
    """COM 异常 → 中文人话。异常类名/HRESULT 只进日志，不进这句话。"""
    blob = f"{exc.__class__.__name__} {exc}".lower()
    if "rejected" in blob or "8001010a" in blob or "busy" in blob:
        return f"{label}正忙着（多半是它那边弹了个对话框在等人点）。"
    if "8004" in blob or "not found" in blob or "找不到" in blob:
        return f"{label}没能打开这份图纸。"
    return f"{label}{action}失败了，可能是 CAD 没能正常启动，或图纸损坏。"


class ComChannel(DwgChannel):
    """驱动本机 CAD（AutoCAD / 中望 / 浩辰）用 COM 做另存转换。

    依赖：本机装了 CAD + 装了 pywin32。两者缺一，available() 给中文原因，不抛栈。
    """

    name = "com"
    label = "CAD 通道"

    def __init__(self, cfg: dict | None = None) -> None:
        self._cfg = cfg

    def _conf(self) -> dict:
        return self._cfg if self._cfg is not None else load_dwg_config()

    def _com_cfg(self, cfg: dict) -> dict:
        section = cfg.get("com")
        return section if isinstance(section, dict) else {}

    def _vendor(self, cfg: dict) -> str:
        com = self._com_cfg(cfg)
        return str(com.get("vendor") or _DEFAULTS["com_vendor"]).strip().lower()

    def _vendor_label(self, cfg: dict) -> str:
        return _VENDOR_LABELS.get(self._vendor(cfg), "CAD")

    def _progids(self, cfg: dict) -> tuple[str, ...]:
        """候选 ProgID。config 的 com.progid 可直接覆盖（现场遇到别的牌子时不用改代码）。"""
        com = self._com_cfg(cfg)
        override = com.get("progid")
        if isinstance(override, str) and not _is_placeholder(override):
            return (override.strip(),)
        if isinstance(override, (list, tuple)):
            picked = tuple(str(x).strip() for x in override if str(x).strip())
            if picked:
                return picked
        return _VENDOR_PROGIDS.get(self._vendor(cfg), ())

    def available(self) -> tuple[bool, str]:
        try:
            cfg = self._conf()
        except Exception as e:
            _log(f"读取 dwg 配置失败: {e.__class__.__name__}: {e}")
            return False, "读不到 DWG 通道配置（config/dwg.yaml 可能格式有误）。"

        vendor = self._vendor(cfg)
        progids = self._progids(cfg)
        if not progids:
            return False, (
                f"config/dwg.yaml 里的 com.vendor 填的是「{vendor}」，暂时不支持。"
                "可选：autocad（AutoCAD）、zwcad（中望）、gcad（浩辰）。"
            )
        try:
            _, pythoncom = _import_com()
        except ImportError as e:
            _log(f"pywin32 不可用: {e.__class__.__name__}: {e}")
            return False, "本机还没装 pywin32，CAD 通道用不了。"

        label = self._vendor_label(cfg)
        # 只查注册表（CLSIDFromProgID 不会拉起 CAD）——探测可用性不该把 CAD 启起来
        for progid in progids:
            try:
                pythoncom.CLSIDFromProgID(progid)
                return True, ""
            except Exception as e:                   # 未注册时 pywin32 抛 com_error
                _log(f"ProgID 未注册 {progid}: {e.__class__.__name__}: {e}")
        return False, (f"本机没有找到可以调用的 {label}"
                       "（没装，或装了还没启动过一次，自动化接口没注册）。")

    # -- 对外 --

    def dwg_to_dxf(self, dwg_path: str, out_dxf: str) -> str:
        return self._convert(dwg_path, out_dxf, "dxf")

    def dxf_to_dwg(self, dxf_path: str, out_dwg: str) -> str:
        return self._convert(dxf_path, out_dwg, "dwg")

    # -- 内部 --

    def _saveas_type(self, cfg: dict, kind: str) -> tuple[int, str]:
        """另存格式代号 →（代号, 来源说明）。配置优先；内置表标注「待现场核实」。"""
        com = self._com_cfg(cfg)
        table = com.get("saveas_type")
        if isinstance(table, dict) and table.get(kind) is not None:
            raw = table.get(kind)
            try:
                return int(raw), "config/dwg.yaml 的 com.saveas_type"
            except (TypeError, ValueError):
                raise DwgChannelError(
                    f"config/dwg.yaml 的 com.saveas_type.{kind} 要填一个整数"
                    f"（CAD 的另存格式代号），现在填的是「{raw}」。"
                ) from None
        version = _dxf_version(cfg)
        value = _ACAD_SAVEAS_FALLBACK.get((version, kind))
        if value is None:
            raise DwgChannelError(
                f"没有为 {version} 版本的 {kind.upper()} 准备另存格式代号"
                f"（config/dwg.yaml 的 com.saveas_type.{kind} 没填）。"
            )
        return value, "内置表（待现场核实）"

    def _open_app(self, win32client, cfg: dict):
        """(app, 是否是我们拉起来的)。先蹭已经开着的 CAD，蹭不到才新拉一个。"""
        progids = self._progids(cfg)
        label = self._vendor_label(cfg)
        for progid in progids:
            try:
                app = win32client.GetActiveObject(progid)
                _log(f"COM 接上了正在运行的 {progid}")
                return app, False
            except Exception as e:
                _log(f"没有正在运行的 {progid}: {e.__class__.__name__}: {e}")
        for progid in progids:
            try:
                app = win32client.Dispatch(progid)
                _log(f"COM 启动了 {progid}")
                return app, True
            except Exception as e:
                _log(f"启动 {progid} 失败: {e.__class__.__name__}: {e}")
        raise DwgChannelError(f"没能启动 {label}。")

    def _convert(self, src_path: str, out_path: str, kind: str) -> str:
        self.require()
        cfg = self._conf()
        label = self._vendor_label(cfg)
        action = "另存图纸"

        src = Path(src_path)
        if not src.is_file():
            raise DwgChannelError(f"要转换的图纸文件不在了：{src}。")
        out = Path(out_path)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            _log(f"建输出目录失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError(f"存不到目标目录：{out.parent}（目录不在或不可写）。") from e

        saveas_type, origin = self._saveas_type(cfg, kind)
        _log(f"COM 另存格式代号 {kind}={saveas_type}（来源：{origin}）")

        win32client, pythoncom = _import_com()
        visible = bool(self._com_cfg(cfg).get("visible", _DEFAULTS["com_visible"]))

        co_ready = False
        try:
            # 在 Qt 工作线程里调 COM 必须先初始化；主线程重复调会抛，忽略即可
            pythoncom.CoInitialize()
            co_ready = True
        except Exception as e:
            _log(f"CoInitialize 跳过: {e.__class__.__name__}: {e}")

        app = None
        started = False
        doc = None
        try:
            app, started = self._open_app(win32client, cfg)
            try:
                app.Visible = visible
            except Exception as e:                  # 有些国产 CAD 不认这个属性，不致命
                _log(f"设置 Visible 失败（忽略）: {e.__class__.__name__}: {e}")
            try:
                doc = app.Documents.Open(str(src))
                doc.SaveAs(str(out), saveas_type)
            except DwgChannelError:
                raise
            except Exception as e:
                _log(f"COM {action}失败: {e.__class__.__name__}: {e}")
                raise DwgChannelError(_com_error_text(e, label, action)) from e
        finally:
            self._release(app, doc, started)
            if co_ready:
                try:
                    pythoncom.CoUninitialize()
                except Exception as e:
                    _log(f"CoUninitialize 失败（忽略）: {e.__class__.__name__}: {e}")

        if not out.is_file():
            raise DwgChannelError(
                f"{label}说已经另存，但目标位置没见到文件：{out}。"
                "可能是另存格式代号（config/dwg.yaml 的 com.saveas_type）和本机 CAD 对不上。"
            )
        return str(out)

    @staticmethod
    def _release(app, doc, started: bool) -> None:
        """收尾：关掉我们打开的文档；只有我们自己拉起来的 CAD 才 Quit。

        蹭的是运营已经开着的 CAD 时绝不 Quit——那会连人家没存的图一起关掉。
        """
        if doc is not None:
            try:
                doc.Close(False)          # False = 不再存一次（上一步已经 SaveAs 过）
            except Exception as e:
                _log(f"关闭文档失败（忽略）: {e.__class__.__name__}: {e}")
        if app is not None and started:
            try:
                app.Quit()
            except Exception as e:
                _log(f"退出 CAD 失败（忽略）: {e.__class__.__name__}: {e}")


# ---------- 兜底通道 ----------

class NullChannel(DwgChannel):
    """一个都不可用时的占位：available() 说明原因，任何转换调用抛中文 DwgChannelError。"""

    name = "none"
    label = "未配置通道"

    def __init__(self, reason: str = "") -> None:
        self.reason = reason or _NO_CHANNEL_HINT

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def dwg_to_dxf(self, dwg_path: str, out_dxf: str) -> str:
        raise DwgChannelError(self.reason)

    def dxf_to_dwg(self, dxf_path: str, out_dwg: str) -> str:
        raise DwgChannelError(self.reason)


# ---------- 选型 ----------

def _libredwg(conf: dict) -> DwgChannel | None:
    """LibreDWG 读图通道（Win7 安装包随包带，见 `bll/dwg/libredwg.py`）；本机没有就是 None。"""
    from bll.dwg.libredwg import LibreDwgChannel

    lib = LibreDwgChannel(conf)
    return lib if lib.available()[0] else None


def get_channel(cfg: dict | None = None) -> DwgChannel:
    """按 config/dwg.yaml 的 channel 取通道：oda / com / libredwg / auto。

    配置写错不抛异常——返回 NullChannel，让设置页能把中文原因显示出来。
    **`oda`（模板缺省）而 ODA 找不到时退到 LibreDWG 读图通道**（2026-10-22 用户「只要保证 win7 可以读 cad」）：
    Win7 上官网的 ODA 起不来、旧版又下不到，那几台机器的 dwg.yaml 写的都是 `oda`；本机没有 LibreDWG
    （Win10 安装包不带）就照旧交 ODA 通道，原因还是 ODA 那一句。
    """
    conf = cfg if cfg is not None else load_dwg_config()
    picked = str(conf.get("channel") or "oda").strip().lower()
    if picked == "oda":
        oda = OdaChannel(conf)
        if oda.available()[0]:
            return oda
        return _libredwg(conf) or oda
    if picked == "com":
        return ComChannel(conf)
    if picked == "libredwg":
        from bll.dwg.libredwg import LibreDwgChannel

        return LibreDwgChannel(conf)
    if picked in ("auto", ""):
        return auto_channel(conf)
    return NullChannel(
        f"config/dwg.yaml 里的 channel 填的是「{picked}」，不认识，"
        "只认 oda（ODA 转换器）、com（本机 CAD）、libredwg（LibreDWG 读图通道）与 auto。"
    )


def auto_channel(cfg: dict | None = None) -> DwgChannel:
    """自动挑：先 ODA（不依赖 CAD、更稳），再 CAD，再 LibreDWG（只读）；都不行返回 NullChannel。"""
    conf = cfg if cfg is not None else load_dwg_config()
    oda = OdaChannel(conf)
    oda_ok, oda_why = oda.available()
    if oda_ok:
        return oda
    com = ComChannel(conf)
    com_ok, com_why = com.available()
    if com_ok:
        return com
    lib = _libredwg(conf)
    if lib is not None:
        return lib
    return NullChannel(
        f"{_NO_CHANNEL_HINT}\n转换器通道：{oda_why}\nCAD 通道：{com_why}"
    )
