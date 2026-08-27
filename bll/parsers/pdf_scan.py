"""扫描件/图片的视觉辅助识别 —— **辅助录入**，不是自动抽取。

⚠ 实测结论（2026-08-27，qwen-vl-max 对 samples/26.8.17山东冠鲁回传合同.pdf）：
识别质量**不可用于自动入库**。两轮实测（含加强提示词与提高到 2560px 分辨率）：
- 供方/需方**颠倒**，公司名「百川」认成「莒州」；
- 加强提示词后更糟：**编造出不存在的公司名**（"临清市宏程玻璃有限责任公司"）；
- 合计面积 1283.86 认成 19000（那是定金）、1970.84、1900.0，三次三个数；
- 连版面描述都是错的（说表格 6 列且列名全错，实际是 编号/高度H/宽度W/数量/面积/单价/金额）；
- 6 个关键字段最好一轮只命中 1 个（合同号）。

因此本模块的定位是（铁律 1「规则 > AI」、铁律 2「数字不由 LLM 静默落地」）：
1. **有电子原件就绝不用它**。回传合同的电子原件就是那份合同 XLS，扫描件只作签章凭证；
   `prefer_source()` 会把这个判断固化下来。
2. 没有电子原件时（客户微信发的拍照单、手写单），识别结果只作**录入辅助**：
   每个字段都带 `needs_review=True`，界面必须逐字段让人核对后才入库，
   绝不允许把 ScanExtraction 直接落进业务表。
3. 结果对象自带中文警示语（`warning`），界面要原样显示给用户，不许省略。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# 给用户看的固定警示（界面必须显示；措辞已按实测结论定，不要弱化）
SCAN_WARNING = (
    "以下内容由 AI 从扫描件识别，实测经常出错（认错公司名、数字看串行、甚至编造内容），"
    "只能当作录入时的参考，每一项都必须对照原件人工核对后才能保存。"
)


@dataclass
class ScanField:
    """识别出的一个字段。value 一律视为待核，绝不直接入库。"""

    key: str
    label: str
    value: str = ""
    needs_review: bool = True     # 恒为 True，不提供改成 False 的路径


@dataclass
class ScanExtraction:
    """一次扫描件识别的结果（辅助录入用）。"""

    source_file: str = ""
    fields: list[ScanField] = field(default_factory=list)
    raw_text: str = ""
    warning: str = SCAN_WARNING
    model: str = ""

    def as_review_rows(self) -> list[tuple[str, str]]:
        """(字段中文名, 识别值) 列表，供界面渲染成逐行核对表。"""
        return [(f.label, f.value or "未识别出") for f in self.fields]


def prefer_source(scan_path: str | Path, sibling_files: list[str] | None = None) -> str:
    """判断该用扫描件识别还是用电子原件。

    返回 "electronic"（存在同单据的电子原件，用它，别识别扫描件）
    或 "scan"（只有扫描件，只能辅助识别）。

    判据：同目录/同批文件里存在 xls/xlsx/docx 等可解析原件即认为有电子原件——
    这类原件是逐格准确的，没有任何理由拿识别结果去替代它。
    """
    if not sibling_files:
        return "scan"
    electronic_ext = {".xls", ".xlsx", ".docx", ".csv"}
    for name in sibling_files:
        if Path(name).suffix.lower() in electronic_ext:
            return "electronic"
    return "scan"


_CONTRACT_FIELDS = (
    ("contract_no", "合同号"),
    ("supplier", "供方"),
    ("customer", "需方"),
    ("order_date", "订货日期"),
    ("delivery_date", "交货日期"),
    ("total_area_m2", "合计面积"),
    ("total_amount", "合计金额"),
)


def extract_contract_scan(image_bytes: bytes, *, cfg: dict | None = None,
                          source_file: str = "") -> ScanExtraction:
    """从合同扫描件识别字段（辅助录入）。

    调用方**必须**把返回的 warning 显示给用户，并让用户逐字段核对后才入库。
    识别失败时返回空 fields 的结果，不抛异常（辅助功能不该挡住主流程）。
    """
    from bll.ai.llm_client import (
        LlmError,
        attach_images,
        bytes_image_data_uri,
        chat,
        extract_json_object,
    )

    prompt = (
        "这是一张钢化玻璃加工承揽合同的扫描件。请抽取下列字段，只输出一个 JSON 对象：\n"
        + "{" + ", ".join(f'"{k}":{v}' for k, v in _CONTRACT_FIELDS) + "}\n"
        "规则：值必须是图上真实看到的字符，逐字抄录；\n"
        "看不清或图上没有的字段一律填 null——**填 null 永远比猜一个好**，\n"
        "绝对不许编造公司名、单号或数字。"
    )
    try:
        uri = bytes_image_data_uri(image_bytes, max_edge=2000, quality=90)
        messages = attach_images([{"role": "user", "content": prompt}], [uri])
        result = chat(messages, cfg=cfg, use_vision=True, json_mode=True, temperature=0.0)
    except LlmError as exc:
        return ScanExtraction(source_file=source_file, raw_text=str(exc))

    obj = extract_json_object(result.content) or {}
    fields = [
        ScanField(key=key, label=label,
                  value="" if obj.get(key) is None else str(obj.get(key)))
        for key, label in _CONTRACT_FIELDS
    ]
    return ScanExtraction(
        source_file=source_file,
        fields=fields,
        raw_text=result.content,
    )


def extract_jpeg_from_pdf(pdf_path: str | Path) -> bytes | None:
    """从扫描版 PDF 里抠出内嵌 JPEG（这类 PDF 通常整页就是一张图）。

    找不到返回 None（不抛）。多图时取最大的那张（正文页）。
    """
    try:
        raw = Path(pdf_path).read_bytes()
    except OSError:
        return None
    best: bytes | None = None
    pos = 0
    while True:
        start = raw.find(b"\xff\xd8\xff", pos)
        if start < 0:
            break
        end = raw.find(b"\xff\xd9", start)
        if end < 0:
            break
        blob = raw[start:end + 2]
        if best is None or len(blob) > len(best):
            best = blob
        pos = end + 2
    return best
