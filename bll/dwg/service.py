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
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_app_config
from bll.dwg.channels import DwgChannelError, get_channel
from bll.dwg.dxf_reader import read_dxf, read_drawing
from bll.parsers.registry import detect_format, dwg_version
from schemas.dwg import DrawingDoc

log = logging.getLogger(__name__)


def _cache_root() -> Path:
    cfg = load_app_config()
    return Path(str(cfg.get("data_root") or "D:/明之言ERPF系统_data")) / "cache"


def _file_key(path: Path) -> str:
    """源文件指纹（内容 sha256 前 16 位）：内容变了缓存自然失效。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def convert_dwg_to_dxf(dwg_path: str | Path, *, use_cache: bool = True) -> Path:
    """DWG → DXF（走配置选定的 CAD 通道）。命中缓存直接返回。

    通道不可用 / 转换失败时抛 DwgChannelError（message 是中文人话，可直接上界面）。
    """
    src = Path(dwg_path)
    if not src.is_file():
        raise DwgChannelError(f"找不到图纸文件：{src}")
    out_dir = _cache_root() / "dxf"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{src.stem}_{_file_key(src)}.dxf"
    if use_cache and out.is_file():
        if dxf_complete(out):
            return out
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
    channel.dwg_to_dxf(str(src), str(out))
    if not dxf_complete(out) and not _retry_with_audit(channel, src, out):
        try:
            out.unlink()       # 半截产物不留在缓存里，留着下次命中又是同一趟
        except OSError:
            pass
        raise DwgChannelError(
            "转出来的 DXF 不完整（文件没有结尾）"
            + ("，按「审核并修复」重转一次也还是半截。这份图纸转换器处理不了，"
               "请用 CAD 打开它另存为 DXF（或另存成 2013 版 DWG）再放进来。"
               if _audit_retry_enabled() and _is_oda(channel) else
               "，转换可能中途失败了；请重试，反复出现请检查磁盘空间与转换器是否被杀毒软件拦住。"))
    return out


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


def _retry_with_audit(channel, src: Path, out: Path) -> bool:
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
        channel.dwg_to_dxf(str(src), str(out), audit=True)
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
    dxf_path: str = ""
    why: str = ""


def resolve_dxf_path(path: str | Path, *, fmt: str = "") -> tuple[Path | None, str]:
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
        return convert_dwg_to_dxf(src), ""
    except DwgChannelError as exc:
        return None, str(exc)
    except OSError as exc:
        return None, f"转换图纸时读写出错：{exc}"


def open_drawing_full(path: str | Path, *, fmt: str = "", ezdoc=None,
                      with_pieces: bool = True) -> DrawingRead:
    """一次解析，读全一份图纸（文字 + 小图 + 玻璃）。**不抛**：读不了把原因放 `why`。

    `ezdoc` 传已经 `ezdxf.readfile` 好的 Drawing 可以再省一次解析（调用方手上有的话）。
    """
    out = DrawingRead()
    dxf, why = resolve_dxf_path(path, fmt=fmt)
    if dxf is None:
        out.why = why
        return out
    out.dxf_path = str(dxf)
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
        out.why = str(exc)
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

    from bll.dwg.sheets import read_sheet_index

    out.sheets = read_sheet_index(dxf, doc=ezdoc)
    if with_pieces:
        from bll.dwg.pieces import read_pieces

        out.pieces = read_pieces(ezdoc, out.sheets, path=str(src))
    return out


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
                "why": f"读取通道配置时出错：{exc}", "exe": "", "source": ""}
    exe, source = "", ""
    if isinstance(channel, OdaChannel):
        try:
            exe, source = channel.resolve_exe(cfg)
        except Exception:  # noqa: BLE001
            exe, source = "", ""
    return {"channel": channel.name, "label": channel.label, "ok": bool(ok), "why": why,
            "exe": exe, "source": source}


def channel_hint() -> str:
    """转换失败时该往哪儿指，**按通道现状说**（2026-09-22 用户「说是要配通道，但是通道已经有了」）。

    此前三处（格式页读图、图纸转 PDF、统一入口的说明）转换一失败就一律接一句「配好 CAD 通道再来读」，
    而那次失败的真因是转换器对那份图吐了半截文件——通道是通的，人照着提示去设置页什么都改不了。
    通道通着就明说「不是通道没配」，指向这份图本身；通道不通才指去设置页。
    """
    try:
        ok = bool(channel_status().get("ok"))
    except Exception:  # noqa: BLE001 - 状态都查不了就按不通说，至少指路不空
        ok = False
    if ok:
        return ("转换器本身是通的，不是通道没配——是这份图纸它转不出来。可以用 CAD 打开这份图另存为"
                " DXF（或另存成 2013 版 DWG）再放进来。")
    return "本机还没有可用的 CAD 通道，到设置页「CAD 通道」配好转换器再来读。"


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
        return False, f"读取通道配置时出错：{exc}"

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
            return False, f"造测试图纸时出错：{exc}"
        t0 = time.perf_counter()
        try:
            dwg = channel.dxf_to_dwg(str(src), str(work / "探针.dwg"))
            back = channel.dwg_to_dxf(dwg, str(work / "探针_回转.dxf"))
        except DwgChannelError as exc:
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[dwg] 探针转换异常: {exc!r}", file=sys.stderr, flush=True)
            return False, "转换过程出了意外错误，请重试；反复出现请联系管理员。"
        seconds = time.perf_counter() - t0
        try:
            doc2 = read_dxf(back)
            layers = set(doc2.layers)
        except ValueError as exc:
            return False, f"转出来的 DXF 读不回来：{exc}"
        if "ERPF-探针" not in layers:
            return False, "转换跑完了，但转出来的图里没有我们画进去的图层，转换器可能没正常工作。"
        return True, (f"通道已打通：{channel.label}，DXF 转 DWG 再转回来共用了 {seconds:.1f} 秒，"
                      "图层与文字都在。")
    finally:
        shutil.rmtree(str(work), ignore_errors=True)


def open_drawing(path: str | Path, *, thumbnail_dir: str | Path | None = None,
                 convert_dwg: bool = True, fmt: str = "") -> DrawingDoc:
    """读一张图纸（DXF 直读；DWG 视配置自动转换后读）。

    转换不可用时不抛异常：返回 read_drawing() 的基础信息版并把中文原因放进 warnings，
    界面据此提示用户去设置页配 CAD 通道。

    `fmt`：调用方按内容判好的格式（"dxf" / "dwg"），留空 = 老行为（detect_format +
    后缀兜底）。2026-09-17 随核对框「按内容判档」补上：没这个口子的话，一份没有后缀的
    DXF 判得出也读不了（`detect_format` 对 DXF 返回 unknown，它没有魔数）。
    """
    src = Path(path)
    fmt = str(fmt or "").strip() or detect_format(src)
    if fmt == "dxf" or src.suffix.lower() == ".dxf":
        doc = read_dxf(src)
        doc.channel = "dxf"
        return doc
    if fmt != "dwg":
        raise ValueError("这个文件不是 DWG/DXF 图纸，无法读取")

    base = read_drawing(src, thumbnail_dir=thumbnail_dir)   # 版本号 + 缩略图 + warnings
    if not convert_dwg:
        return base
    try:
        dxf_path = convert_dwg_to_dxf(src)
    except DwgChannelError as e:
        base.warnings.append(str(e))
        return base
    except OSError as e:
        base.warnings.append(f"转换图纸时读写出错：{e}")
        return base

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
        task = [dict(r) for r in conn.execute(
            "SELECT tl.id, ts.id AS task_sheet_id, ts.task_no, ts.customer,"
            " ts.project_name, tl.glass_no, tl.width_mm,"
            " tl.height_mm, tl.qty, tl.process_req"
            " FROM task_lines tl JOIN task_sheets ts ON ts.id = tl.task_sheet_id"
            " WHERE tl.process_req LIKE ?"
            " ORDER BY tl.id LIMIT 200",
            (f"%{no}%",),
        )]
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
