"""CAD 图纸域数据契约（pydantic）：DWG/DXF 抽取产物与生成入参。

口径：
- 读图产物统一为 DrawingDoc（不区分来源是 ODA 转出的 DXF 还是 COM 直读），
  这样上层（图号关联、AI 工具、UI）只认一种结构；
- 坐标一律用图纸单位原值（玻璃加工图惯例是 mm），不做换算；
- 文本抽取保留原文与图层名——图层是分辨"标注文字/编号/标题栏"的主要线索；
- 抽不到的字段留默认值，绝不猜（铁律 3）。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class TextEntity(BaseModel):
    """图上的一条文字（TEXT/MTEXT/尺寸标注文字/块属性）。"""

    text: str = ""
    layer: str = ""
    x: float | None = None
    y: float | None = None
    height: float | None = None          # 字高（图纸单位）
    kind: str = "TEXT"                   # TEXT / MTEXT / ATTRIB / DIMENSION
    block_name: str = ""                 # kind=ATTRIB 时所属块名
    tag: str = ""                        # kind=ATTRIB 时的属性标签
    space: str = ""                      # 在哪个布局里：Model / 图纸空间布局名（2026-09-21）


class BlockRef(BaseModel):
    """块引用（图框、标题栏、图例等常以块出现）。"""

    name: str = ""
    layer: str = ""
    x: float | None = None
    y: float | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    space: str = ""                      # 在哪个布局里（2026-09-21）


class DrawingDoc(BaseModel):
    """一份图纸的结构化抽取结果。"""

    source_file: str = ""
    source_format: str = ""              # dwg / dxf
    dwg_version: str = ""                # AC1032 等（源文件是 DWG 时）
    dxf_version: str = ""                # AC1027 等（转换/读取到的 DXF 版本）
    channel: str = ""                    # oda / com / dxf（直接读 DXF）
    layers: list[str] = Field(default_factory=list)
    layouts: list[str] = Field(default_factory=list)              # Model + 图纸空间布局名
    texts: list[TextEntity] = Field(default_factory=list)
    blocks: list[BlockRef] = Field(default_factory=list)
    entity_counts: dict[str, int] = Field(default_factory=dict)   # 实体类型 → 个数
    drawing_nos: list[str] = Field(default_factory=list)          # 从文字里识出的图号
    thumbnail_path: str = ""             # 内嵌缩略图落盘路径（有则填）
    warnings: list[str] = Field(default_factory=list)             # 如实记录降级/缺失


class GlassPiece(BaseModel):
    """编号图要画的一片玻璃（来自料单/任务单明细行）。"""

    glass_no: str = ""
    width_mm: float = 0.0
    height_mm: float = 0.0
    qty: int = 1
    note: str = ""                       # 加工要求摘要（异形/孔位等，画在编号下方）


class NumberingPlanSpec(BaseModel):
    """编号图生成入参（参数化模板；数值全部来自订单数据，不由生成器编造）。"""

    title: str = ""                      # 图框标题（项目名/任务单号）
    drawing_no: str = ""                 # 本图图号
    pieces: list[GlassPiece] = Field(default_factory=list)
    columns: int = 0                     # 每行摆几片；0=自动按纸幅算
    gap_mm: float = 200.0                # 片间距（图纸单位）
    scale_note: str = ""                 # 比例说明文字（如"1:50"）
