"""手绘/拍照料单的**行级**识别结构。

为什么另起一个结构：原先的 `pdf_scan.ScanExtraction` 是「一份合同的若干平铺字段」，
表达不了「手绘料单第 3 行的宽度可疑」。手绘料单是一张表，错误是按**格**发生的，
护栏也得按格来。

`pdf_scan.py`（合同扫描件辅助录入）2026-09-16 起应用里就没人 import，2026-10-04 随 D4 删了；
**这里的 `ScanCell` 连同 `scan_material` / `scan_selfcheck` 就是活着的视觉识别护栏**
（tests/test_scan_selfcheck.py 锁着，CLAUDE.md 明令不放宽），只增不减：

- `ScanCell.needs_review` **恒为 True**，没有改成 False 的路径；
- `confidence` 只给 `low` / `medium`，**永远不给 high**——2026-08-27 实测模型会
  信心十足地编造公司名，它自报的置信度毫无参考价值；
- 任何一格有问题的行，`selected` 默认 False（不勾选就不入库）。

`bbox` 是这一格在原图上的位置，界面用它把可疑的格子高亮出来，让人对着原图核。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 手绘料单认的列（与 material_lines 的字段对齐）
COLUMNS = (
    ("glass_no", "玻璃编号"),
    ("product_config", "玻璃配置"),
    ("width_mm", "宽"),
    ("height_mm", "高"),
    ("qty", "数量"),
    ("piece_area_m2", "单件面积"),
    ("total_area_m2", "总面积"),
    ("remark", "备注"),
)

COLUMN_ZH = dict(COLUMNS)


@dataclass
class ScanCell:
    """识别出的一格。"""

    key: str
    raw: str = ""
    #: low | medium。**没有 high**——模型自报的高置信度不可信
    confidence: str = "low"
    #: 在原图上的位置 (x, y, w, h)，界面据此高亮
    bbox: tuple[float, float, float, float] | None = None

    #: 恒 True。留成字段是为了让界面能读，但没有任何代码路径把它置 False
    needs_review: bool = True

    def as_text(self) -> str:
        return (self.raw or "").strip()


@dataclass
class ScanRow:
    """识别出的一行。"""

    index: int
    cells: dict[str, ScanCell] = field(default_factory=dict)
    #: 自检发现的问题（中文人话）。非空 → 这一行默认不勾选入库
    issues: list[str] = field(default_factory=list)
    #: 这一行是不是「合计」行（自检要拿它跟明细对账）
    is_total: bool = False
    #: 用户勾选了要入库。**有 issue 时恒 False**
    selected: bool = False

    def get(self, key: str) -> str:
        cell = self.cells.get(key)
        return cell.as_text() if cell else ""

    def number(self, key: str) -> float | None:
        """取数值。读不出返回 None——**不猜、不用 0 顶替**。"""
        text = self.get(key).replace(",", "").replace("，", "").strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None

    def sync_selection(self) -> None:
        """有问题的行一律取消勾选。"""
        if self.issues:
            self.selected = False


@dataclass
class ScanTable:
    """一张手绘/拍照料单的识别结果。"""

    source_path: str = ""
    rows: list[ScanRow] = field(default_factory=list)
    #: 整表级的问题（如合计对不上）
    issues: list[str] = field(default_factory=list)
    #: 模型对这张表的说明（原样保留，不当结论用）
    note: str = ""

    @property
    def detail_rows(self) -> list[ScanRow]:
        return [r for r in self.rows if not r.is_total]

    @property
    def total_row(self) -> ScanRow | None:
        for r in self.rows:
            if r.is_total:
                return r
        return None

    @property
    def clean_rows(self) -> list[ScanRow]:
        return [r for r in self.detail_rows if not r.issues]

    @property
    def problem_rows(self) -> list[ScanRow]:
        return [r for r in self.detail_rows if r.issues]

    def summary_text(self) -> str:
        """一句中文人话。**把注意力引到可疑的行上**，而不是笼统说「全部待核」。"""
        n = len(self.detail_rows)
        if not n:
            return "没有从这张图里读出任何料单行。"
        bad = self.problem_rows
        head = f"识别出 {n} 行"
        if self.issues:
            head += f"；整表有 {len(self.issues)} 处对不上"
        if bad:
            head += f"；其中 {len(bad)} 行自检没过，已默认不勾选"
        head += ("。这 " + str(n - len(bad)) + " 行自检算得平，但仍需逐格对着原图核对——"
                 "识别结果不能直接入库。")
        return head
