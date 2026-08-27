"""玻璃编号图（DXF）参数化生成：把料单/任务单明细排成网格示意图，车间凭此对号取片。

定位
----
`bll/dwg` 层的"写图"侧（读图侧产出 schemas.dwg.DrawingDoc）。
入参只认 schemas.dwg.NumberingPlanSpec / GlassPiece；产出 ezdxf Drawing（DXF R2010），
后续由 ODA File Converter 转 DWG（config/dwg.yaml 的 oda_converter_path）。
本模块不 import ui、不读数据库、不联网（铁律 9）。

口径
----
- 图上每一个尺寸数字都来自入参 GlassPiece.width_mm/height_mm，生成器不换算、不取整、
  更不补默认值（铁律 1/3）。矩形按真实 mm 画（1 图纸单位 = 1 mm），"比例"只是标题栏上的
  一行说明文字（scale_note），不缩放几何。
- 料单行宽或高缺失（None / 非正数）→ **跳过该行**并在返回的 skipped 里如实报告，
  绝不用 0 或猜测值顶上（铁律 3）。调用方有义务把 skipped 展示给运营部。
- 数量缺失（qty 为 None/非正）→ GlassPiece.qty 记 0，图上画「数量未提供」，
  不静默按 1 片处理。
- 标题栏里 title/drawing_no/scale_note/generated_at 为空一律画「未提供」，不留白让人误判。
- 生成日期**必须由调用方传入**（generated_at 参数），模块内不调 datetime.now()——
  同一份 spec 必须生成同一份 DXF，否则测试无法复现（2026-08-27 拍板）。

踩坑
----
- 2026-08-27：DXF 默认文字样式 STANDARD 绑的是 txt.shx，AutoCAD/中望打开后中文全是问号或
  方框。本模块另建 TEXT_STYLE_NAME 样式绑 TrueType 黑体（simhei.ttf），所有文字都用它；
  现场机器没这个字体时 CAD 会自行回落其它字体，文件本身仍合法。
- 2026-08-27：中文路径存盘走 ezdxf 的 str 路径即可（内部以 utf-8 打开文本流），
  但父目录要自己 mkdir，ezdxf 不会代建，否则报 FileNotFoundError。
- 2026-08-27：R2010 及以上的 DXF 恒为 utf-8，不要手动指定 encoding='gbk'，
  否则中文编号在 CAD 里变乱码。

常量说明（铁律 4 的边界）
------------------------
下面的模块常量是**制图排版**参数（字高下限、行距、每行片数上限、备注截断长度），
属于"图长什么样"，不是工厂业务限值/词表/规则参数，故不进 config。
若现场要调版式，再在 config/dwg.yaml 加 numbering_plan 段并改这里现读
（dwg.example.yaml 目前没有该段，2026-08-27 记）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import ezdxf
from ezdxf.document import Drawing
from ezdxf.enums import TextEntityAlignment

from schemas.dwg import GlassPiece, NumberingPlanSpec
from schemas.order import MaterialLine

# ---------------------------------------------------------------- 图纸级常量

# DXF 版本：R2010(AC1024) 是 ODA File Converter 与各家 CAD 都稳的中间版本；
# 再新的 2018 在部分老版中望上打开异常，故写图统一落 R2010（读图侧另说）。
DXF_VERSION = "R2010"

# 文字样式：见文件头"踩坑"。simhei.ttf 是 Windows 自带黑体，笔画粗、缩印后仍清晰。
TEXT_STYLE_NAME = "ERPF-中文"
TEXT_STYLE_FONT = "simhei.ttf"

# 图层名与 ACI 颜色号。分层是为了车间打图时能单独关掉备注层/尺寸层出"干净编号图"。
LAYER_OUTLINE = "ERPF-轮廓"    # 玻璃外框；7=白（黑底显白、白底显黑，出图最稳）
LAYER_GLASS_NO = "ERPF-编号"   # 玻璃编号；2=黄，屏幕上最跳，是这张图的主角
LAYER_DIM = "ERPF-尺寸"        # 宽×高、数量；4=青
LAYER_NOTE = "ERPF-备注"       # 加工要求摘要；8=灰，弱化，不抢编号
LAYER_TITLE = "ERPF-标题栏"    # 标题/图号/比例/日期；7=白

LAYER_COLORS: dict[str, int] = {
    LAYER_OUTLINE: 7,
    LAYER_GLASS_NO: 2,
    LAYER_DIM: 4,
    LAYER_NOTE: 8,
    LAYER_TITLE: 7,
}

# ---------------------------------------------------------------- 排版常量

# 自动排布（spec.columns=0）每行片数上限：编号图通常按 A3 横排出，
# 一行超过 6 片后单片在纸上就只剩指甲盖大，编号读不出来。
AUTO_COLUMNS_MAX = 6

# 片间距兜底值：与 NumberingPlanSpec.gap_mm 的默认值一致；
# spec 传了非正数（0/负）会让相邻片贴死甚至压字，按此值兜底而不是照单全收。
DEFAULT_GAP_MM = 200.0

# 字高 = 片短边 × 该系数。取 0.08 是因为一片 2000mm 的玻璃配 160mm 字高，
# 1:50 出图约合纸面 3.2mm，接近制图常用的 3.5 号字。
NO_TEXT_HEIGHT_RATIO = 0.08
# 尺寸/数量/备注相对编号字高的比例：编号是主角，附注小一号但仍要能读。
DIM_TEXT_HEIGHT_RATIO = 0.65

# 字高下限：1:50 出图时 60mm 图纸单位 ≈ 纸面 1.2mm，再小打印/复印后糊成一团。
MIN_TEXT_HEIGHT_MM = 60.0
# 字高上限：超大片（如 6m 幕墙板）按比例算会得到上千 mm 的字，压满整片挡住轮廓。
MAX_TEXT_HEIGHT_MM = 400.0

# 行距系数：行间空白 = 字高 × 0.6，制图习惯（太密看着黏连，太疏浪费纸）。
TEXT_LINE_GAP_RATIO = 0.6
# 片下方文字块与矩形底边的留白 = 字高 × 该系数。
TEXT_BLOCK_PAD_RATIO = 0.5

# 备注截断长度（字符）：编号图只放摘要，长备注在料单/任务单里看；
# 24 字约等于一片 2m 玻璃下方一行能排下的量，超出补省略号并保留原文在库里。
NOTE_MAX_CHARS = 24
NOTE_ELLIPSIS = "…"

# 标题栏字高：跟着全图最大片的编号字高走（大图配大标题），但夹在上下限之间。
TITLE_TEXT_SCALE = 1.5
MIN_TITLE_TEXT_HEIGHT_MM = 120.0
MAX_TITLE_TEXT_HEIGHT_MM = 600.0
SUBTITLE_TEXT_HEIGHT_RATIO = 0.55   # 图号/比例/日期行相对主标题的字高比
# 标题栏与第一排玻璃之间的留白 = 主标题字高 × 该系数。
TITLE_BLOCK_GAP_RATIO = 1.2

# 宽度估算用的字宽系数（只用于算列距，不影响任何落图数字）：
# 中日韩全角字约等于 1 个字高宽，ASCII 约 0.55。
CJK_CHAR_WIDTH_RATIO = 1.0
ASCII_CHAR_WIDTH_RATIO = 0.55

# mm 数字保留几位小数后再去尾零：玻璃下料精度到 0.1mm，留 2 位足够且不会引入伪精度。
MM_DECIMALS = 2

# 缺值占位文案（铁律 3：显示「未提供」，绝不编数）。
MISSING_TEXT = "未提供"
# pieces 为空时画在图上的说明（不抛异常、不给空白图让人以为是软件坏了）。
EMPTY_PLAN_TEXT = "本图无可绘制的玻璃编号：明细为空，或所有明细行的宽/高未提供。"


# ---------------------------------------------------------------- 数据结构


@dataclass(frozen=True)
class SkippedLine:
    """被跳过的料单行（宽/高缺失）。reason 是给运营部看的中文人话（铁律 6）。"""

    seq: int | None
    glass_no: str
    reason: str

    def describe(self) -> str:
        """单行人话，例：第 3 行 编号 A-12：高未提供。"""
        where = f"第 {self.seq} 行" if self.seq is not None else "某行"
        who = f"编号 {self.glass_no}" if self.glass_no else f"编号{MISSING_TEXT}"
        return f"{where} {who}：{self.reason}"


def format_skipped(skipped: list[SkippedLine]) -> str:
    """把跳过清单拼成一段中文说明，供 UI 直接展示；无跳过则返回空串。"""
    if not skipped:
        return ""
    head = f"有 {len(skipped)} 条明细缺宽或高，未画入编号图："
    return head + "；".join(item.describe() for item in skipped) + "。"


# ---------------------------------------------------------------- 入参构造


def spec_from_material_lines(
    lines: list[MaterialLine],
    *,
    title: str = "",
    drawing_no: str = "",
    columns: int = 0,
    gap_mm: float = DEFAULT_GAP_MM,
    scale_note: str = "",
) -> tuple[NumberingPlanSpec, list[SkippedLine]]:
    """料单明细行 → 编号图生成入参。

    返回 **二元组** `(spec, skipped)`：
    - spec：只含宽高齐全的行，顺序与入参一致（不排序、不合并同编号）；
    - skipped：宽或高缺失/非正的行清单，调用方必须展示（铁律 3，不允许静默丢行）。

    其它口径：
    - qty 缺失或非正 → GlassPiece.qty = 0，出图时画「数量未提供」，不按 1 片处理；
    - glass_no 为空 → 保留该片（尺寸是真的），编号位置画「未提供」；
    - note 取 MaterialLine.remark 原文（画图时才截断），不拼接图号等其它字段。
    """
    pieces: list[GlassPiece] = []
    skipped: list[SkippedLine] = []

    for line in lines:
        missing = _missing_size_reasons(line.width_mm, line.height_mm)
        if missing:
            skipped.append(
                SkippedLine(seq=line.seq, glass_no=line.glass_no, reason="，".join(missing))
            )
            continue
        qty = line.qty if (line.qty is not None and line.qty > 0) else 0
        pieces.append(
            GlassPiece(
                glass_no=line.glass_no,
                width_mm=float(line.width_mm),      # type: ignore[arg-type]  已排除 None
                height_mm=float(line.height_mm),    # type: ignore[arg-type]
                qty=qty,
                note=(line.remark or "").strip(),
            )
        )

    spec = NumberingPlanSpec(
        title=title,
        drawing_no=drawing_no,
        pieces=pieces,
        columns=columns,
        gap_mm=gap_mm,
        scale_note=scale_note,
    )
    return spec, skipped


def _missing_size_reasons(width_mm: float | None, height_mm: float | None) -> list[str]:
    """列出宽/高的缺失理由（中文人话）；返回空列表表示尺寸齐全。"""
    reasons: list[str] = []
    for label, value in (("宽", width_mm), ("高", height_mm)):
        if value is None:
            reasons.append(f"{label}{MISSING_TEXT}")
        elif value <= 0:
            reasons.append(f"{label}不是正数（原值 {_fmt_mm(float(value))}）")
    return reasons


# ---------------------------------------------------------------- 排布计算


@dataclass(frozen=True)
class _Cell:
    """一片玻璃在图上的落位：矩形左下角坐标 + 该片自适应字高。"""

    piece: GlassPiece
    x_left: float
    y_bottom: float
    h_no: float      # 编号字高
    h_dim: float     # 尺寸/数量/备注字高


def _resolve_columns(count: int, columns: int) -> int:
    """确定每行片数。columns>0 照办；<=0 走自动：开方取近似方阵，再压到 AUTO_COLUMNS_MAX。"""
    if columns > 0:
        return columns
    if count <= 0:
        return 1
    return max(1, min(int(math.ceil(math.sqrt(count))), AUTO_COLUMNS_MAX))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _text_heights(piece: GlassPiece) -> tuple[float, float]:
    """按片的短边算自适应字高（大片大字），并夹在上下限之间避免小片糊成一团。"""
    base = min(piece.width_mm, piece.height_mm) * NO_TEXT_HEIGHT_RATIO
    h_no = _clamp(base, MIN_TEXT_HEIGHT_MM, MAX_TEXT_HEIGHT_MM)
    h_dim = _clamp(h_no * DIM_TEXT_HEIGHT_RATIO, MIN_TEXT_HEIGHT_MM, MAX_TEXT_HEIGHT_MM)
    return h_no, h_dim


def _est_text_width(text: str, height: float) -> float:
    """估算一行文字的图纸宽度。只用于算列距/行距，绝不落到图上的任何尺寸数字里。"""
    units = 0.0
    for ch in text:
        units += CJK_CHAR_WIDTH_RATIO if ord(ch) > 0x2E80 else ASCII_CHAR_WIDTH_RATIO
    return units * height


def _below_lines(piece: GlassPiece) -> list[tuple[str, str]]:
    """片矩形下方要写的行：[(文字, 图层)]，自上而下。

    - 尺寸行恒有；
    - 数量行：qty>1 写「数量N片」，qty<=0 写「数量未提供」，qty==1 不写（默认单片，无需占地方）；
    - 备注行：note 非空才写，超长截断。
    """
    lines: list[tuple[str, str]] = [
        (f"{_fmt_mm(piece.width_mm)}×{_fmt_mm(piece.height_mm)}", LAYER_DIM),
    ]
    if piece.qty <= 0:
        lines.append((f"数量{MISSING_TEXT}", LAYER_DIM))
    elif piece.qty > 1:
        lines.append((f"数量{piece.qty}片", LAYER_DIM))
    note = _truncate_note(piece.note)
    if note:
        lines.append((note, LAYER_NOTE))
    return lines


def _truncate_note(note: str) -> str:
    note = (note or "").strip()
    if len(note) <= NOTE_MAX_CHARS:
        return note
    return note[:NOTE_MAX_CHARS] + NOTE_ELLIPSIS


def _block_height(piece: GlassPiece, h_dim: float) -> float:
    """片矩形下方文字块占用的高度（含与矩形之间的留白）。"""
    n = len(_below_lines(piece))
    pad = h_dim * TEXT_BLOCK_PAD_RATIO
    return pad + n * h_dim + max(0, n - 1) * h_dim * TEXT_LINE_GAP_RATIO


def _block_width(piece: GlassPiece, h_no: float, h_dim: float) -> float:
    """片占用的横向宽度：矩形宽与各行文字估算宽取大（文字居中，可能比窄片更宽）。"""
    widths = [piece.width_mm, _est_text_width(_glass_no_text(piece), h_no)]
    widths += [_est_text_width(text, h_dim) for text, _ in _below_lines(piece)]
    return max(widths)


def _glass_no_text(piece: GlassPiece) -> str:
    return piece.glass_no.strip() or MISSING_TEXT


def _fmt_mm(value: float) -> str:
    """mm 数字文本化：整数不带小数点，小数去尾零（1736.0→'1736'，4653.80→'4653.8'）。"""
    text = f"{value:.{MM_DECIMALS}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _layout_cells(spec: NumberingPlanSpec, y_top: float) -> list[_Cell]:
    """网格排布：行优先（左→右、上→下），列宽/行高按全图最大片统一，保证互不重叠。

    统一格距而不是逐片紧排，是因为编号图要的是"整齐好数"，不是省纸；
    统一格距也让"相邻片包围盒不相交"成为结构性保证，不依赖运气。
    """
    pieces = list(spec.pieces)
    if not pieces:
        return []

    gap = spec.gap_mm if spec.gap_mm > 0 else DEFAULT_GAP_MM
    cols = _resolve_columns(len(pieces), spec.columns)

    heights = [_text_heights(p) for p in pieces]
    cell_w = max(_block_width(p, hn, hd) for p, (hn, hd) in zip(pieces, heights))
    max_h = max(p.height_mm for p in pieces)
    band = max(_block_height(p, hd) for p, (_, hd) in zip(pieces, heights))

    pitch_x = cell_w + gap
    pitch_y = max_h + band + gap

    cells: list[_Cell] = []
    for index, (piece, (h_no, h_dim)) in enumerate(zip(pieces, heights)):
        row, col = divmod(index, cols)
        center_x = col * pitch_x + cell_w / 2.0
        row_top = y_top - row * pitch_y
        cells.append(
            _Cell(
                piece=piece,
                x_left=center_x - piece.width_mm / 2.0,
                y_bottom=row_top - piece.height_mm,
                h_no=h_no,
                h_dim=h_dim,
            )
        )
    return cells


# ---------------------------------------------------------------- 生成


def build_numbering_dxf(spec: NumberingPlanSpec, *, generated_at: str = "") -> Drawing:
    """按 spec 生成编号图 DXF 文档（不落盘）。

    generated_at 由调用方传入（ISO `YYYY-MM-DD`），本函数不取系统时间——
    同一份 spec + 同一个日期必须产出同一份图，测试才可复现。空串画「未提供」。

    每片的实体构成：闭合 LWPOLYLINE ×1（ERPF-轮廓）+ 编号 TEXT ×1（片内居中，ERPF-编号）
    + 尺寸 TEXT ×1（ERPF-尺寸）+ 数量 TEXT ×0/1（ERPF-尺寸）+ 备注 TEXT ×0/1（ERPF-备注）。
    标题栏恒为 5 行 TEXT（ERPF-标题栏）；pieces 为空时另加 1 行说明 TEXT（ERPF-备注）。
    """
    doc = ezdxf.new(DXF_VERSION, setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4          # 4 = 毫米，CAD 插入/打印按 mm 认
    _ensure_text_style(doc)
    _ensure_layers(doc)

    msp = doc.modelspace()
    grid_top = _draw_title_block(msp, spec, generated_at)

    cells = _layout_cells(spec, grid_top)
    if not cells:
        _add_text(msp, EMPTY_PLAN_TEXT, (0.0, grid_top), MIN_TITLE_TEXT_HEIGHT_MM,
                  LAYER_NOTE, TextEntityAlignment.TOP_LEFT)
        return doc

    for cell in cells:
        _draw_piece(msp, cell)
    return doc


def write_numbering_dxf(
    spec: NumberingPlanSpec,
    out_path: str | Path,
    *,
    generated_at: str = "",
) -> str:
    """生成并存盘，返回绝对路径字符串。父目录不存在会自动建。

    中文路径可直接用：R2010 及以上 DXF 恒为 utf-8，ezdxf 内部按 str 路径开文本流，
    不要另传 encoding（见文件头"踩坑"）。
    """
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = build_numbering_dxf(spec, generated_at=generated_at)
    doc.saveas(str(path))
    return str(path.resolve())


# ---------------------------------------------------------------- 绘制细节


def _ensure_text_style(doc: Drawing) -> None:
    if TEXT_STYLE_NAME not in doc.styles:
        doc.styles.add(TEXT_STYLE_NAME, font=TEXT_STYLE_FONT)


def _ensure_layers(doc: Drawing) -> None:
    for name, color in LAYER_COLORS.items():
        if name not in doc.layers:
            doc.layers.add(name, color=color)


def _add_text(msp, text: str, insert: tuple[float, float], height: float,
              layer: str, align: TextEntityAlignment):
    entity = msp.add_text(
        text,
        height=height,
        dxfattribs={"layer": layer, "style": TEXT_STYLE_NAME},
    )
    entity.set_placement(insert, align=align)
    return entity


def _title_heights(spec: NumberingPlanSpec) -> tuple[float, float]:
    """标题栏字高：跟全图最大片的编号字高走，再夹到上下限；副行按比例缩，但不低于字高下限。"""
    if spec.pieces:
        max_h_no = max(_text_heights(p)[0] for p in spec.pieces)
    else:
        max_h_no = MIN_TEXT_HEIGHT_MM
    h_title = _clamp(max_h_no * TITLE_TEXT_SCALE,
                     MIN_TITLE_TEXT_HEIGHT_MM, MAX_TITLE_TEXT_HEIGHT_MM)
    h_sub = max(h_title * SUBTITLE_TEXT_HEIGHT_RATIO, MIN_TEXT_HEIGHT_MM)
    return h_title, h_sub


def _title_lines(spec: NumberingPlanSpec, generated_at: str) -> list[str]:
    """标题栏 5 行：标题 / 图号 / 比例 / 生成日期 / 统计。空值一律写「未提供」。"""
    n_known = sum(p.qty for p in spec.pieces if p.qty > 0)
    n_unknown = sum(1 for p in spec.pieces if p.qty <= 0)
    stat = f"共 {len(spec.pieces)} 种编号、{n_known} 片"
    if n_unknown:
        stat += f"（另有 {n_unknown} 种编号的数量{MISSING_TEXT}）"
    return [
        spec.title.strip() or MISSING_TEXT,
        f"图号：{spec.drawing_no.strip() or MISSING_TEXT}",
        f"比例：{spec.scale_note.strip() or MISSING_TEXT}",
        f"生成日期：{generated_at.strip() or MISSING_TEXT}",
        stat,
    ]


def _draw_title_block(msp, spec: NumberingPlanSpec, generated_at: str) -> float:
    """在 y<=0 的顶部左对齐画标题栏，返回网格第一排的顶边 y（标题栏下方）。"""
    h_title, h_sub = _title_heights(spec)
    lines = _title_lines(spec, generated_at)

    y = 0.0
    for index, text in enumerate(lines):
        height = h_title if index == 0 else h_sub
        _add_text(msp, text, (0.0, y), height, LAYER_TITLE, TextEntityAlignment.TOP_LEFT)
        y -= height * (1.0 + TEXT_LINE_GAP_RATIO)
    return y - h_title * TITLE_BLOCK_GAP_RATIO


def _draw_piece(msp, cell: _Cell) -> None:
    piece = cell.piece
    x0, y0 = cell.x_left, cell.y_bottom
    x1, y1 = x0 + piece.width_mm, y0 + piece.height_mm

    # 轮廓：闭合 LWPOLYLINE，四个角按逆时针（左下→右下→右上→左上）。
    msp.add_lwpolyline(
        [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
        close=True,
        dxfattribs={"layer": LAYER_OUTLINE},
    )

    # 编号：片内居中（这张图的主角，字最大）。
    center = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)
    _add_text(msp, _glass_no_text(piece), center, cell.h_no,
              LAYER_GLASS_NO, TextEntityAlignment.MIDDLE_CENTER)

    # 尺寸/数量/备注：矩形正下方逐行下排，横向居中。
    line_top = y0 - cell.h_dim * TEXT_BLOCK_PAD_RATIO
    for text, layer in _below_lines(piece):
        _add_text(msp, text, (center[0], line_top), cell.h_dim,
                  layer, TextEntityAlignment.TOP_CENTER)
        line_top -= cell.h_dim * (1.0 + TEXT_LINE_GAP_RATIO)
