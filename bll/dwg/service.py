"""图纸服务层：把「转换通道 + DXF 读取 + 缩略图 + 图号关联」串成上层可用的少数几个入口。

上层（整理页的转换、核对、AI 工具）只调这里，不直接碰 channels/dxf_reader/thumbnails 的组合逻辑。
（独立的「图纸」页 2026-09-05 已裁，本模块的能力保留给格式页与预览用。）

口径：
- open_drawing()：DXF 直读；DWG 先经 CAD 通道转成 DXF 再读——通道不可用时**不报错**，
  退回 read_drawing() 的「只给版本号+缩略图+warnings」结果，让界面照样能显示基本信息
  （铁律 3：如实说读不到，不猜图里有什么；铁律 6：通道缺失是配置问题，说人话给指引）。
- 转换产物落在 data_root/cache/dxf/ 下（按源文件 sha256 前 16 位命名），命中缓存直接复用——
  同一张图反复打开不必每次跑转换器（ODA 一次转换要几秒）。
- link_drawing_nos()：把图里识别出的图号与库里的料单/任务单对起来，产出可读的关联结果。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext
from bll.dwg.channels import DwgChannelError, DwgStopped, get_channel
from bll.dwg.dxf_reader import read_dxf, read_drawing
from bll.numfmt import fmt_num
from bll.parsers.registry import detect_format, dwg_version
from schemas.dwg import DrawingDoc

log = logging.getLogger(__name__)


def _cache_root() -> Path:
    """`<data_root>/cache`。数据盘只认 `bll.config.data_root()` 那一处（2026-10-04；延迟 import，
    换 `bll.config._data_root` 就换得到这里——原先自己读 `load_app_config()["data_root"]`，
    自检与测试的隔离都换不到它，`test_oda_real` 真往数据盘的 `cache/dxf` 写过）。"""
    from bll.config import data_path

    return data_path("cache")


def _file_key(path: Path) -> str:
    """源文件指纹（内容 sha256 前 16 位）：内容变了缓存自然失效。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def convert_dwg_to_dxf(dwg_path: str | Path, *, use_cache: bool = True,
                       should_stop=None) -> Path:
    """DWG → DXF（走配置选定的 CAD 通道）。命中缓存直接返回。

    通道不可用 / 转换失败时抛 DwgChannelError（message 是中文人话，可直接上界面）；
    `should_stop` 给了且被按下时抛 `DwgStopped`（它是 DwgChannelError 的子类），缓存里什么都不留。

    **缓存与并发（2026-10-04 卡顿排查实测）**：
    - 缓存名只按内容：`cache/dxf/<内容 sha256 前 16 位>.dxf`。原先名字里带文件名，同一张图改个名
      再放进来就再转一遍——真实缓存里 4 份一模一样的 12.6MB DXF 就是这么来的。老名字
      （`<文件名>_<指纹>.dxf`）里完整的那份照样认（`_legacy_cached`，升级上来的机器不用再转一遍），
      以后新转的只按指纹存。
    - **每个产物一把锁**：同一张 DWG 两件活同时转（比如转 PDF 时明言AI 也在读这张图），原先
      两边都往同一个缓存文件里写，三轮里两轮报「存不到目标位置」。现在第二件拿到锁之后**再看一眼**
      缓存是不是已经完整了，是就直接用，不再叫一次转换器。
    """
    src = Path(dwg_path)
    if not src.is_file():
        raise DwgChannelError(f"找不到图纸文件：{src}")
    out_dir = _cache_root() / "dxf"
    out_dir.mkdir(parents=True, exist_ok=True)
    key = _file_key(src)
    out = out_dir / f"{key}.dxf"
    if use_cache and dxf_complete(out):
        return out                 # 快路：完整的缓存不用排队（产物是 os.replace 换上去的，不会读到半截）
    if use_cache:
        legacy = _legacy_cached(out_dir, key)
        if legacy is not None:
            return legacy          # 老版本按「文件名_指纹」存的那份，内容一样，接着用，不再转一遍
    lock = _lock_for(out)
    _acquire_stoppable(lock, should_stop)
    try:
        return _convert_locked(src, out, use_cache, should_stop)
    finally:
        lock.release()


def _acquire_stoppable(lock: threading.Lock, should_stop) -> None:
    """拿产物锁。给了 `should_stop` 就每 0.25 秒看一眼：别的活正占着这张图转换（最长几分钟）时，
    这边按「停止」要当场停，不许干等到那边转完（复核 2026-10-04）。"""
    if should_stop is None:
        lock.acquire()
        return
    while not lock.acquire(timeout=0.25):
        if should_stop():
            raise DwgStopped()
    if should_stop():
        lock.release()
        raise DwgStopped()


def _convert_locked(src: Path, out: Path, use_cache: bool, should_stop) -> Path:
    """拿到产物锁之后的那一段（见 convert_dwg_to_dxf）。"""
    if use_cache and out.is_file():
        if dxf_complete(out):
            return out         # 等锁的这段时间，前一件活已经转好了
        # 缓存里躺着一份没写完的 DXF（2026-09-21 在 cache/dxf 里实见一份：951KB、
        # 缺 ENDSEC/EOF，ezdxf 报 DXFStructureError）。**命中它就等于永远读不了这张图**
        # ——转换器中途被杀 / 磁盘满 / 拷贝断了都会留下这种半截文件。扔掉重转一次。
        log.warning("缓存的 DXF 不完整，重新转换：%s", out)
        try:
            out.unlink()
        except OSError:
            pass
    channel = get_channel()
    channel.require()          # 不可用即抛中文原因
    try:
        _to_dxf(channel, src, out, should_stop)
        ok = dxf_complete(out) or _retry_with_audit(channel, src, out, should_stop)
    except DwgStopped:
        # 停在「审核并修复」那一趟时，缺省那一趟的半截 DXF 已经落在缓存里了：
        # 「缓存里什么都不留」（复核 2026-10-04）
        if not dxf_complete(out):
            try:
                out.unlink()
            except OSError:
                pass
        raise
    if not ok:
        try:
            out.unlink()       # 半截产物不留在缓存里，留着下次命中又是同一趟
        except OSError:
            pass
        raise DwgChannelError(
            "转出来的 DXF 不完整（文件没有结尾）"
            + ("，按「审核并修复」重转一次也还是半截，这份图纸转换器处理不了。"
               if _audit_retry_enabled() and _is_oda(channel) else
               "，转换可能中途失败了。"))
    return out


def _legacy_cached(out_dir: Path, key: str) -> Path | None:
    """2026-10-04 之前的缓存名是 `<文件名>_<指纹>.dxf`。指纹一样就是同一份内容转出来的，
    完整的那份直接用——升级上来的机器不用把转过的图再转一遍。半截的不认（也不删，留给老规矩）。"""
    try:
        hits = sorted(out_dir.glob(f"*_{key}.dxf"))
    except OSError:
        return None
    for p in hits:
        if dxf_complete(p):
            return p
    return None


#: 每个缓存产物一把锁（键是规范化的路径）。字典只增不减：一张图一把，量很小。
_LOCKS_GUARD = threading.Lock()
_OUT_LOCKS: dict[str, threading.Lock] = {}


def _lock_for(out: Path) -> threading.Lock:
    key = os.path.normcase(os.path.abspath(str(out)))
    with _LOCKS_GUARD:
        lock = _OUT_LOCKS.get(key)
        if lock is None:
            lock = _OUT_LOCKS[key] = threading.Lock()
        return lock


def _to_dxf(channel, src: Path, out: Path, should_stop, **opts) -> None:
    """调通道转一次。`should_stop` 只在给了的时候才往下传——别家通道（COM、测试替身）不收这个参数。
    收它的是 ODA 与 LibreDWG（类上 `stoppable = True`，2026-10-22）。"""
    if should_stop is not None and (_is_oda(channel) or getattr(type(channel), "stoppable", False) is True):
        opts["should_stop"] = should_stop
    channel.dwg_to_dxf(str(src), str(out), **opts)


def _is_oda(channel) -> bool:
    from bll.dwg.channels import OdaChannel

    return isinstance(channel, OdaChannel)


def _audit_retry_enabled() -> bool:
    """转出半截时要不要按「审核并修复」再转一次。**代码层缺省开**（升级机器读不到新增配置项）。"""
    try:
        from bll.config import load_dwg_config

        value = (load_dwg_config() or {}).get("oda_retry_audit", True)
    except Exception:  # noqa: BLE001
        value = True
    return value is None or bool(value)


def _retry_with_audit(channel, src: Path, out: Path, should_stop=None) -> bool:
    """转出来的 DXF 是半截的：按「审核并修复」再转一次，返回这次转全了没有（2026-09-22）。

    真实案例 `玻璃加工图-ZH99901264格拉斯1045（采光井）(1)(2).dwg`（客户微信发来的 5.4MB 加工图）：
    图里有一批面域实体（AcDbRegion），转换器建模失败，缺省设置下**吐出 951KB 的半截 DXF 却退出码 0**，
    换任何输出版本都一样；开「审核并修复」（ODA 命令行第 7 个参数）2 秒转出完整的 35MB DXF。
    审核修复平时不开（更慢），只在转出半截时补一枪——只对 ODA 通道有意义。
    """
    if not _is_oda(channel) or not _audit_retry_enabled():
        return False
    from bll.dwg.channels import OdaChannel

    # 缺省那一趟留下的报告（哪几处实体建模失败）先收起来：审核修复那一趟多半不再报错，
    # 报告会被当成「这次没报告」删掉，而「这份图缺省转不全」这件事读图的人得知道
    report = OdaChannel.report_path(out)
    earlier = ""
    try:
        if report.is_file():
            earlier = "\n".join(ln for ln in report.read_text(encoding="utf-8", errors="replace").splitlines()
                                if ln.strip() and not ln.startswith("#"))
    except OSError:
        earlier = ""
    log.warning("转出来的 DXF 不完整，按「审核并修复」重转：%s", src)
    try:
        _to_dxf(channel, src, out, should_stop, audit=True)
    except DwgStopped:
        raise                  # 人按了停止：别当成「审核修复也没成」接着说下去
    except DwgChannelError as exc:
        log.warning("审核修复重转也失败：%s", exc)
        return False
    if not dxf_complete(out):
        return False
    try:
        later = ""
        if report.is_file():
            later = "\n".join(ln for ln in report.read_text(encoding="utf-8", errors="replace").splitlines()
                              if ln.strip() and not ln.startswith("#"))
        report.write_text("# audit=1 retry=1\n" + (later or earlier), encoding="utf-8")
    except OSError:
        pass
    return True


def conversion_notes(dxf_path: str | Path) -> list[str]:
    """转换器留在产物旁边的报告 → 一两句人话（没有报告就是空表）。

    有产物不等于转全了：报告里的「General modeling failure」是转换器对某几处实体（面域 / 三维实体
    这类）建模失败——按审核修复转出来的图里，那几处可能缺失或走样。**读图的人得知道**（铁律 3）。
    """
    from bll.dwg.channels import OdaChannel

    try:
        report = OdaChannel.report_path(Path(str(dxf_path)))
        if not report.is_file():
            return []
        text = report.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    head = lines[0] if lines and lines[0].startswith("#") else ""
    body = [ln for ln in lines if not ln.startswith("#")]
    retried = "retry=1" in head
    if not body and not retried:
        return []
    import re

    failures = sum(1 for ln in body if "failure" in ln.lower() or "error" in ln.lower())
    kinds = sorted({m.group(1) for ln in body for m in [re.search(r"AcDb(\w+)", ln)] if m})
    what = "、".join(_ENTITY_ZH.get(k, k) for k in kinds[:4]) if kinds else "若干实体"
    if retried:
        said = ("这份图按缺省设置只能转出半截，已按「审核并修复」重转成功"
                + (f"；转换器报告有 {failures or len(body)} 处实体转换失败（{what}）" if body else "")
                + "——那几处内容可能缺失或走样，图上其它内容照常。")
    else:
        said = (f"转换器报告：这份图里有 {failures or len(body)} 处实体转换失败（{what}）"
                + ("，已按「审核并修复」转出" if "audit=1" in head else "")
                + "——那几处内容可能缺失或走样，图上其它内容照常。")
    return [said]


_ENTITY_ZH = {"Region": "面域", "3dSolid": "三维实体", "Body": "实体", "Surface": "曲面",
              "Hatch": "填充", "Image": "图像", "Proxy": "代理实体"}


@dataclass
class DrawingRead:
    """一份图纸一次读全：文字（DrawingDoc）+ 小图（SheetIndex）+ 玻璃（PieceIndex）。

    2026-09-21 起「提取文字」「转 Excel 清单」「AI 的 read_drawing_text」都从这里拿——
    三个读法各自 `ezdxf.readfile` 一遍的话，真实 20MB 编号图就是 45 秒而不是 15 秒。
    `doc is None` 时 `why` 是中文原因（DWG 通道没配好 / 文件坏了）。
    """

    doc: DrawingDoc | None = None
    sheets: object | None = None        # bll.dwg.sheets.SheetIndex
    pieces: object | None = None        # bll.dwg.pieces.PieceIndex
    features: object | None = None      # bll.dwg.features.FeatureIndex：每片的孔、门夹、外形（2026-10-20 电动门）
    frames: object | None = None        # bll.dwg.frame_strips.FrameStrips：每张图上粘附框画在哪几条边（2026-11-03）
    #: bll.dwg.detail_frames.DetailIndex：加工图插件那种「一片一张详图」读出的每一片（2026-11-09 武清；已并进 features）
    details: object | None = None
    dxf_path: str = ""
    why: str = ""
    #: 解析好的 ezdxf 文档：只在 `open_drawing_full(keep_doc=True)` 时留着（图纸清单要接着画编号对照图，
    #: 省一次解析，2026-10-21）。别的调用方不留——一份 20MB 的图纸解析出来占几百 MB
    ezdoc: object | None = None
    #: 照哪几条「这家图纸的读法」读的（`bll/dwg/conventions`，2026-11-28 第四步）：标题，程序自己认得的图是空的
    conventions: list[str] = field(default_factory=list)


def resolve_dxf_path(path: str | Path, *, fmt: str = "",
                     should_stop=None) -> tuple[Path | None, str]:
    """DWG → 缓存里的 DXF；DXF 原样返回。返回 (DXF 路径, 读不了的中文原因)。"""
    src = Path(path)
    if not src.is_file():
        return None, f"找不到文件：{src.name}"
    fmt = str(fmt or "").strip() or detect_format(src)
    if fmt == "dxf" or src.suffix.lower() == ".dxf":
        return src, ""
    if fmt != "dwg":
        return None, "这个文件不是 DWG/DXF 图纸，无法读取"
    try:
        return convert_dwg_to_dxf(src, should_stop=should_stop), ""
    except DwgChannelError as exc:
        return None, errtext.said(exc)
    except OSError as exc:
        return None, f"转换图纸时读写出错：{errtext.said(exc)}"


def open_drawing_full(path: str | Path, *, fmt: str = "", ezdoc=None,
                      with_pieces: bool = True, should_stop=None,
                      max_dxf_mb: float = 0, keep_doc: bool = False) -> DrawingRead:
    """一次解析，读全一份图纸（文字 + 小图 + 玻璃）。**不抛**：读不了把原因放 `why`。

    `ezdoc` 传已经 `ezdxf.readfile` 好的 Drawing 可以再省一次解析（调用方手上有的话）。
    `max_dxf_mb > 0`：要解析的 DXF（DWG 就是转出来的那份）超过这么多 MB 就不解析，`why` 是那一句人话，
    `dxf_path` 照样填上（转换本身是成了的）。只给「自动」那几条路用（收件箱读订单文件夹，2026-10-04 复核）。
    `keep_doc=True`：把解析好的 ezdxf 文档留在 `ezdoc` 上（图纸清单接着画编号对照图用，2026-10-21）。
    """
    out = DrawingRead()
    dxf, why = resolve_dxf_path(path, fmt=fmt, should_stop=should_stop)
    if dxf is None:
        out.why = why
        return out
    out.dxf_path = str(dxf)
    if ezdoc is None and max_dxf_mb:
        try:
            _refuse_if_too_big(Path(dxf), max_dxf_mb,
                               "这份 DXF 图纸" if str(dxf) == str(Path(path)) else "这份 DWG 转成 DXF 后")
        except DrawingTooLarge as exc:
            out.why = errtext.said(exc)
            return out
    if ezdoc is None:
        try:
            import ezdxf

            ezdoc = ezdxf.readfile(str(dxf))
        except Exception:  # noqa: BLE001 - 坏文件说人话，不吐堆栈
            log.exception("读 DXF 失败：%s", dxf)
            out.why = "这份图纸打不开（文件可能损坏，或者是这个版本还读不了）。"
            return out
    try:
        doc = read_dxf(dxf, doc=ezdoc)
    except ValueError as exc:
        out.why = errtext.said(exc)
        return out
    src = Path(path)
    if str(dxf) != str(src):
        # 保留源文件身份：上层看到的是"这张 DWG"，不是缓存里的中间 DXF（同 open_drawing）
        doc.source_file = str(src)
        doc.source_format = "dwg"
        try:
            doc.dwg_version = dwg_version(src)
        except Exception:  # noqa: BLE001 - 版本号读不出不影响内容
            pass
        try:
            doc.channel = get_channel().name
        except Exception:  # noqa: BLE001
            doc.channel = "oda"
        doc.warnings.extend(conversion_notes(dxf))
    out.doc = doc
    if keep_doc:
        out.ezdoc = ezdoc

    from bll.dwg.sheets import read_sheet_index

    out.sheets = read_sheet_index(dxf, doc=ezdoc)
    if with_pieces:
        _read_glass(out, ezdoc, src)
        try:
            # 程序什么都没读出来的图：先照「AI 规矩」里记下的这家图纸的读法读一遍（零模型，2026-11-28 第四步）
            from bll.dwg import conventions

            if conventions.load_params().get("enabled", True) and conventions.blank(out):
                parts = conventions.remembered()
                if parts:
                    apply_conventions(out, ezdoc, str(src), parts)
        except Exception:  # noqa: BLE001 - 附加的一步，读坏了别拖累整张图
            log.exception("conventions：照记下的读法读 %s 失败", src)
    return out


def _read_glass(out: DrawingRead, ezdoc, src) -> None:
    """玻璃那几路：玻璃清单、孔与门夹、加工详图、两张清单并一份、粘框的边。照「这家图纸的读法」重读时再走一遍
    （`apply_conventions` 在 `glass_no.extra_numbers` 里调）。"""
    from bll.dwg.pieces import read_pieces

    out.pieces = read_pieces(ezdoc, out.sheets, path=str(src))
    try:
        from bll.dwg.features import read_features

        out.features = read_features(ezdoc)
    except Exception:  # noqa: BLE001 - 数孔数夹是附加的一步，读坏了别拖累整张图
        log.exception("features：读 %s 失败", src)
    try:
        # 加工图插件那种「一片一张详图」（2026-11-09 武清）：编号在每片外框角上的小表里、不在轮廓里，
        # 按小表认出编号、按框收这一片的标注，并进 features（框里那几圈没编号的轮廓换成带编号的这一片）
        from bll.dwg.detail_frames import read_details
        from bll.dwg.features import merge_details

        out.details = read_details(ezdoc)
        out.features = merge_details(out.features, out.details)
    except Exception:  # noqa: BLE001 - 附加的一步，读坏了别拖累整张图
        log.exception("detail_frames：读 %s 失败", src)
    try:
        # 孔与门夹那一路认出、玻璃清单那一路没认出的编号并进玻璃清单（2026-11-28：两张清单原先各认各的）
        from bll.dwg.pieces import merge_features

        out.pieces = merge_features(out.pieces, out.features, out.sheets)
    except Exception:  # noqa: BLE001 - 附加的一步，读坏了别拖累整张图
        log.exception("pieces.merge_features：并 %s 失败", src)
    try:
        from bll.dwg.frame_strips import read_frame_strips

        out.frames = read_frame_strips(ezdoc, out.sheets)
    except Exception:  # noqa: BLE001 - 认粘框的边是附加的一步，读坏了别拖累整张图
        log.exception("frame_strips：读 %s 失败", src)


def apply_conventions(out: DrawingRead, ezdoc, src, parts, *, params: dict | None = None) -> list[str]:
    """照「这家图纸的读法」读一张程序认不出的图（`bll/dwg/conventions`）：编号的样子 → 在 `glass_no.extra_numbers` 里
    把玻璃那几路重读一遍；块属性、一条字 → 读成玻璃加进清单。读出了玻璃就改在 `out` 上，回用上的那几条的标题；
    什么都没读出来 `out` 一个字不动、回空表。"""
    from bll.dwg import conventions, glass_no
    from bll.dwg.pieces import PieceIndex, _drawing_refs, _natural, _summary

    from bll.dwg.census import norm, sheet_names

    got = conventions.read_parts(ezdoc, out.doc, parts, index=out.sheets, params=params)
    used: list[str] = []
    names = sheet_names(out)
    if got.numbers:
        trial = DrawingRead(doc=out.doc, sheets=out.sheets)
        with glass_no.extra_numbers(got.numbers):
            _read_glass(trial, ezdoc, src)
        if trial.pieces is not None and names:
            # 小图自己的图号 / 图名哪儿都不当玻璃编号（记下的样子用在别家的图上时，图框里的图号可能正好长这样）
            trial.pieces.pieces = [p for p in trial.pieces.pieces if norm(p.glass_no) not in names]
            trial.pieces.labels_only = [p for p in trial.pieces.labels_only if norm(p.glass_no) not in names]
        if trial.pieces is not None and trial.pieces.ok:
            out.pieces, out.features, out.details, out.frames = trial.pieces, trial.features, trial.details, trial.frames
            nos = [p.glass_no for p in trial.pieces.pieces + trial.pieces.labels_only]
            for title, pats in got.number_parts:
                rxs = [re.compile(x) for x in pats]
                if any(rx.fullmatch(str(no).strip()) for rx in rxs for no in nos):
                    used.append(title)
    if got.pieces:
        px = out.pieces if out.pieces is not None else PieceIndex(path=str(src))
        known = {p.glass_no for p in px.pieces} | {p.glass_no for p in px.labels_only}
        fresh = [p for p in got.pieces if p.glass_no not in known and norm(p.glass_no) not in names]
        if fresh:
            px.pieces.extend(fresh)
            px.pieces.sort(key=lambda p: _natural(p.glass_no))
            px.drawing_refs = _drawing_refs(px.pieces)
            for f in got.flags:
                if f not in px.unreadable:
                    px.unreadable.append(f)
            px.note = _summary(px)
            out.pieces = px
            used.extend(t for t in got.used if t not in used)
    if used:
        out.conventions = list(dict.fromkeys(list(out.conventions) + used))
    return used


def dxf_complete(path: str | Path) -> bool:
    """这份 DXF 有没有写完：结尾必须是 `EOF` 那一组码。半截文件 ezdxf 会报 missing ENDSEC。"""
    try:
        p = Path(path)
        size = p.stat().st_size
        if size < 16:
            return False
        with open(p, "rb") as f:
            f.seek(max(0, size - 64))
            tail = f.read()
    except OSError:
        return False
    return b"EOF" in tail


def channel_status() -> dict:
    """给设置页 / 关于页看的通道现状：{channel, label, ok, why, exe, source}。不抛。"""
    from bll.config import load_dwg_config
    from bll.dwg.channels import OdaChannel

    try:
        cfg = load_dwg_config()
    except Exception:  # noqa: BLE001
        cfg = {}
    try:
        channel = get_channel(cfg)
        ok, why = channel.available()
    except Exception as exc:  # noqa: BLE001 - 状态查询绝不抛栈
        return {"channel": "", "label": "未配置通道", "ok": False,
                "why": f"读取通道配置时出错：{errtext.said(exc)}", "exe": "", "source": ""}
    exe, source = "", ""
    if isinstance(channel, OdaChannel) or getattr(channel, "name", "") == "libredwg":
        try:
            exe, source = channel.resolve_exe(cfg)
        except Exception:  # noqa: BLE001
            exe, source = "", ""
    return {"channel": channel.name, "label": channel.label, "ok": bool(ok), "why": why,
            "exe": exe, "source": source}


def channel_hint() -> str:
    """转换失败时接在后面的那句原因，**按通道现状说**（2026-09-22 用户「说是要配通道，但是通道已经有了」）。

    此前三处（格式页读图、图纸转 PDF、统一入口的说明）转换一失败就一律接一句「配好 CAD 通道再来读」，
    而那次失败的真因是转换器对那份图吐了半截文件——通道是通的，人照着提示去设置页什么都改不了。
    通道通着就明说「不是通道没配」，指向这份图本身；通道不通才说通道不通。
    2026-09-28 铁律 12：两句都只说原因，不再接「用 CAD 另存为…再放进来」「到设置页配好…」这类下一步。
    """
    try:
        ok = bool(channel_status().get("ok"))
    except Exception:  # noqa: BLE001 - 状态都查不了就按不通说
        ok = False
    if ok:
        return "转换器本身是通的，不是通道没配，是这份图纸它转不出来。"
    return "本机还没有可用的 CAD 通道。"


def probe_channel() -> tuple[bool, str]:
    """实际跑一次往返转换（造一张小 DXF → DWG → DXF）来验证通道真通了。返回 (是否通, 中文说明)。

    2026-09-08：「通道没有打通」这种事光看「路径存在」判断不了——转换器第一次运行会弹许可协议、
    Qt 插件缺失会直接退出，只有真转一次才知道。耗时几秒到几十秒，调用方放到线程里跑。
    """
    import shutil
    import tempfile
    import time

    try:
        channel = get_channel()
        ok, why = channel.available()
        if not ok:
            return False, why
    except Exception as exc:  # noqa: BLE001
        return False, f"读取通道配置时出错：{errtext.said(exc)}"

    if getattr(channel, "read_only", False):
        return _probe_read_only(channel)

    work = Path(tempfile.mkdtemp(prefix="erpf_probe_"))
    try:
        try:
            import ezdxf

            doc = ezdxf.new("R2010")
            doc.layers.add("ERPF-探针", color=3)
            msp = doc.modelspace()
            msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "ERPF-探针"})
            msp.add_text("ERPF", dxfattribs={"layer": "ERPF-探针", "height": 50}).set_placement((10, 10))
            src = work / "探针.dxf"
            doc.saveas(str(src))
        except Exception as exc:  # noqa: BLE001
            return False, f"造测试图纸时出错：{errtext.said(exc)}"
        t0 = time.perf_counter()
        try:
            dwg = channel.dxf_to_dwg(str(src), str(work / "探针.dwg"))
            back = channel.dwg_to_dxf(dwg, str(work / "探针_回转.dxf"))
        except DwgChannelError as exc:
            return False, errtext.said(exc)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[dwg] 探针转换异常: {exc!r}", file=sys.stderr, flush=True)
            return False, "转换过程出了意外错误。"
        seconds = time.perf_counter() - t0
        try:
            doc2 = read_dxf(back)
            layers = set(doc2.layers)
        except ValueError as exc:
            return False, f"转出来的 DXF 读不回来：{errtext.said(exc)}"
        if "ERPF-探针" not in layers:
            return False, "转换跑完了，但转出来的图里没有我们画进去的图层，转换器可能没正常工作。"
        return True, (f"通道已打通：{channel.label}，DXF 转 DWG 再转回来共用了 {seconds:.1f} 秒，"
                      "图层与文字都在。")
    finally:
        shutil.rmtree(str(work), ignore_errors=True)


#: 只读通道的测试图纸里画着的东西（`packaging/win7/libredwg/probe.dwg`，ODA 生成的 AutoCAD 2018 小图）
_PROBE_LAYER = "ERPF-探针"
_PROBE_TEXTS = ("测试图纸 探针", "TZ-01")


def _probe_read_only(channel) -> tuple[bool, str]:
    """只读的通道（LibreDWG）写不了 DWG，往返测不了：读随包那份小图，图层、中文、块属性都要读得回来。"""
    import shutil
    import tempfile
    import time

    probe = channel.probe_file()
    if probe is None:
        return False, f"{channel.label}旁边少了测试图纸 probe.dwg，测不了。"
    work = Path(tempfile.mkdtemp(prefix="erpf_probe_"))
    try:
        t0 = time.perf_counter()
        try:
            back = channel.dwg_to_dxf(str(probe), str(work / "probe.dxf"))
        except DwgChannelError as exc:
            return False, errtext.said(exc)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[dwg] 探针转换异常: {exc!r}", file=sys.stderr, flush=True)
            return False, "转换过程出了意外错误。"
        seconds = time.perf_counter() - t0
        try:
            doc2 = read_dxf(back)
        except ValueError as exc:
            return False, f"转出来的 DXF 读不回来：{errtext.said(exc)}"
        texts = {t.text.strip() for t in doc2.texts}
        if _PROBE_LAYER not in set(doc2.layers) or not all(t in texts for t in _PROBE_TEXTS):
            return False, "转换跑完了，但读回来的图里少了测试图纸上的图层或文字，转换器可能没正常工作。"
        return True, f"通道已打通：{channel.label}，读一份测试图纸用了 {seconds:.1f} 秒，图层、文字与块属性都在。"
    finally:
        shutil.rmtree(str(work), ignore_errors=True)


def open_drawing(path: str | Path, *, thumbnail_dir: str | Path | None = None,
                 convert_dwg: bool = True, fmt: str = "",
                 max_dxf_mb: float = 0, should_stop=None) -> DrawingDoc:
    """读一张图纸（DXF 直读；DWG 视配置自动转换后读）。

    转换不可用时不抛异常：返回 read_drawing() 的基础信息版并把中文原因放进 warnings，
    界面据此提示用户去设置页配 CAD 通道。

    `fmt`：调用方按内容判好的格式（"dxf" / "dwg"），留空 = 老行为（detect_format +
    后缀兜底）。2026-09-17 随核对框「按内容判档」补上：没这个口子的话，一份没有后缀的
    DXF 判得出也读不了（`detect_format` 对 DXF 返回 unknown，它没有魔数）。

    `max_dxf_mb`（2026-10-04 用户拍板）：大于 0 时，要解析的 DXF（DWG 就是转出来的那份）超过
    这么多 MB 就**不解析**，抛 `DrawingTooLarge`（ValueError，消息是一句人话）。只给「自动」那几条路
    （拖进核对框、按库里一单核对、AI 核对的读件）用；人自己点的转换不传，不受限。
    """
    src = Path(path)
    fmt = str(fmt or "").strip() or detect_format(src)
    if fmt == "dxf" or src.suffix.lower() == ".dxf":
        _refuse_if_too_big(src, max_dxf_mb, "这份 DXF 图纸")
        doc = read_dxf(src)
        doc.channel = "dxf"
        return doc
    if fmt != "dwg":
        raise ValueError("这个文件不是 DWG/DXF 图纸，无法读取")

    base = read_drawing(src, thumbnail_dir=thumbnail_dir)   # 版本号 + 缩略图 + warnings
    if not convert_dwg:
        return base
    try:
        dxf_path = convert_dwg_to_dxf(src, should_stop=should_stop)
    except DwgChannelError as e:   # 含 DwgStopped：说「已停下，这一次没有转。」
        base.warnings.append(errtext.said(e))
        return base
    except OSError as e:
        base.warnings.append(f"转换图纸时读写出错：{errtext.said(e)}")
        return base

    _refuse_if_too_big(Path(dxf_path), max_dxf_mb, "这份 DWG 转成 DXF 后")
    doc = read_dxf(dxf_path)
    # 保留源文件身份：上层看到的是"这张 DWG"，不是缓存里的中间 DXF
    doc.source_file = str(src)
    doc.source_format = "dwg"
    doc.dwg_version = base.dwg_version
    doc.thumbnail_path = base.thumbnail_path
    doc.channel = get_channel().name
    doc.warnings.extend(w for w in base.warnings if "需先转 DXF" not in w)
    doc.warnings.extend(conversion_notes(dxf_path))
    return doc


class DrawingTooLarge(ValueError):
    """要解析的 DXF 超过了自动读取的上限。args[0] 是一句人话（说了多大、上限多少，不接下一步）。"""


def _refuse_if_too_big(dxf: Path, max_mb: float, what: str) -> None:
    """DXF 超过 `max_mb` 就抛 DrawingTooLarge。`max_mb <= 0` = 不设限。

    为什么按文件大小：ezdxf 读 DXF 每 MB 约 0.15 秒、8 MB 内存，而且整份读完才能用
    （实测 122MB 的编号图 18 秒、+0.97GB）。看文件大小一下就知道，不用先读。
    上限那个数写成字走 `numfmt.fmt_num`（2026-10-04 第五波 W21：原先 `%g`，配成 0.00001 就印成「1e-05 MB」）。
    """
    try:
        limit = float(max_mb or 0)
    except (TypeError, ValueError):
        limit = 0.0
    if limit <= 0:
        return
    try:
        size_mb = dxf.stat().st_size / (1024 * 1024)
    except OSError:
        return
    if size_mb > limit:
        raise DrawingTooLarge(f"{what}有 {size_mb:.0f} MB，超过自动读取的上限 {fmt_num(limit)} MB，"
                              "这一次没有读。")


# ---------------------------------------------------------------- 图号关联

@dataclass
class DrawingLink:
    """一个图号与库内单据的关联结果。"""

    drawing_no: str
    material_lines: list[dict] = field(default_factory=list)   # 料单里引用该图号的行
    task_lines: list[dict] = field(default_factory=list)       # 任务单加工要求里引用该图号的行

    @property
    def matched(self) -> bool:
        return bool(self.material_lines or self.task_lines)


def link_drawing_nos(conn: sqlite3.Connection, drawing_nos: list[str]) -> list[DrawingLink]:
    """把图号对到库里的料单行与任务单行（图号是 DWG ↔ 单据的唯一连接键）。

    料单侧比对 drawing_no / frame_drawing_no 精确相等；
    任务单侧用「加工要求列包含该图号」（那列写法是「图号：BLJG-201」，可能还带前缀）。
    """
    from bll.store.order_ops import is_order_no, normalize_order_no

    links: list[DrawingLink] = []
    for no in drawing_nos:
        mat = [dict(r) for r in conn.execute(
            # id 要带出来：图纸页的右键菜单靠它回查这一行属于哪份文件（2026-08-29）
            "SELECT ml.id, ml.sheet_name, ml.glass_no, ml.product_config,"
            " ml.width_mm, ml.height_mm,"
            " ml.qty, ml.drawing_no, ml.frame_drawing_no"
            " FROM material_lines ml"
            " WHERE ml.drawing_no = ? OR ml.frame_drawing_no = ?"
            " ORDER BY ml.id LIMIT 200",
            (no, no),
        )]
        # 2026-10-23（用户「合同号和任务单号都弃用，只用订单号」）：任务单这一侧交出去的是订单号
        # （这一单登记的订单号；任务单还没挂单时用任务单号去掉分单序），任务单号本身不再当号交出去
        task = []
        for r in conn.execute(
            "SELECT tl.id, ts.id AS task_sheet_id, ts.task_no AS raw_task_no, o.order_no AS order_order_no,"
            " ts.page_no, ts.customer,"
            " ts.project_name, tl.glass_no, tl.width_mm,"
            " tl.height_mm, tl.qty, tl.process_req"
            " FROM task_lines tl JOIN task_sheets ts ON ts.id = tl.task_sheet_id"
            " LEFT JOIN orders o ON o.id = ts.order_id"
            " WHERE tl.process_req LIKE ?"
            " ORDER BY tl.id LIMIT 200",
            (f"%{no}%",),
        ):
            row = dict(r)
            raw = str(row.pop("raw_task_no", "") or "").strip()
            mine = str(row.pop("order_order_no", "") or "").strip()
            row["order_no"] = mine or (normalize_order_no(raw) if raw and is_order_no(raw) else "")
            task.append(row)
        links.append(DrawingLink(drawing_no=no, material_lines=mat, task_lines=task))
    return links


def summarize_links(links: list[DrawingLink]) -> str:
    """关联结果 → 一句中文摘要（界面/AI 用；没关联上如实说）。"""
    if not links:
        return "图里没有识别出图号"
    hit = [x for x in links if x.matched]
    if not hit:
        return f"识别出 {len(links)} 个图号，但在库里都没有找到对应的料单或任务单"
    bits = []
    for link in hit:
        parts = []
        if link.material_lines:
            parts.append(f"料单 {len(link.material_lines)} 行")
        if link.task_lines:
            parts.append(f"任务单 {len(link.task_lines)} 行")
        bits.append(f"{link.drawing_no}（{'、'.join(parts)}）")
    text = f"识别出 {len(links)} 个图号，其中 {len(hit)} 个在库里有对应：" + "；".join(bits)
    if len(hit) < len(links):
        missing = "、".join(x.drawing_no for x in links if not x.matched)
        text += f"；未找到对应的：{missing}"
    return text
