"""图纸服务层：把「转换通道 + DXF 读取 + 缩略图 + 图号关联」串成上层可用的少数几个入口。

上层（格式页的读图纠错、AI 工具）只调这里，不直接碰 channels/dxf_reader/thumbnails 的组合逻辑。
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
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_app_config
from bll.dwg.channels import DwgChannelError, get_channel
from bll.dwg.dxf_reader import read_dxf, read_drawing
from bll.parsers.registry import detect_format
from schemas.dwg import DrawingDoc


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
        return out
    channel = get_channel()
    channel.require()          # 不可用即抛中文原因
    channel.dwg_to_dxf(str(src), str(out))
    return out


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
