"""把 templates/ 下 Word 模板里的厂家 logo 换成打着记号的空白占位图（2026-11-15）。

用户：「所有锦绣前程的logo图在明之言这边都要扣掉」。模板随包发给每一家，原先两份 Word 合同模板里
嵌着锦绣前程的 logo；现在模板里只留一张空白占位图（位置、框的大小照原来那张），出合同时照本厂资料的
`logo` 换上或拿掉（`bll/company_logo.py`）。生成模板的两个工具最后也做这一步，这个脚本给现成的模板用。

    python tools/neutralize_template_logo.py            # 只列出每份模板里有几张图
    python tools/neutralize_template_logo.py --apply    # 换掉并存回原处

文字一个字不动（`--apply` 之后核一遍：换之前、换之后每一段文字逐字相同）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _texts(doc) -> list[str]:
    out = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            out.extend(cell.text for cell in row.cells)
    return out


def main(argv: list[str]) -> int:
    from docx import Document

    from bll.company_logo import _picture_drawings, neutralize_template
    from tools.make_contract_template import scrub_metadata

    apply = "--apply" in argv
    for path in sorted((ROOT / "templates").glob("*.docx")):
        doc = Document(str(path))
        n = len(_picture_drawings(doc.element))
        print(f"{path.name}：图片 {n} 张")
        if not apply or not n:
            continue
        before = _texts(doc)
        neutralize_template(doc)
        doc.save(str(path))
        scrub_metadata(path)
        after = _texts(Document(str(path)))
        if before != after:
            print(f"  {path.name}：换完之后文字变了，停下", file=sys.stderr)
            return 1
        print(f"  已换成空白占位图（{n} 张）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
