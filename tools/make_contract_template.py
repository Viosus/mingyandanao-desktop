"""把客户的《工程玻璃定作加工合同》原版 Word（docs/大合同模版.docx）变成带占位符的模板。

用法：
    .venv\\Scripts\\python.exe tools\\make_contract_template.py [原版.docx] [输出.docx]
缺省：docs/大合同模版.docx → templates/工程玻璃定作加工合同.docx

为什么要这一步（2026-09-05 用户第 3 条「出的订单就是要和大合同的格式一模一样」）：
原版里要填的地方是一串带下划线的空格（U+2002 与半角空格的混排，被 Word 拆成好几个 run）。
本脚本**只把这些空白 run 换成 `{{键}}`**，段落其它 run 一个字符不动——版式、字体、下划线全部保留，
渲染时（bll/exports_contract.py）值就落在原来画线的位置上。产品表、合计、大写、包装方式那几格
不放占位符，渲染时按锚文本填（它们要按明细行数增删表行）。

键与合同位置的对应见 _BLANK_MAP；改了原版合同重新跑一遍即可，模板进 git 与安装包。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_BLANK_CHARS = "   　\t"

#: (段落锚文本 → 依次填进各段空白的键)。锚按 startswith 匹配（去掉首尾空格后）。
_BLANK_MAP: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("合同编号：", ("contract_no",)),
    ("定作方：", ("customer",)),
    ("甲乙双方经友好协商，现就", ("project_name",)),
    ("方式2乙方负责送货至", ("delivery_address",)),
    ("①、交期：", ("delivery_date",)),
    ("1、合同定金：", ("deposit_days", "deposit_wan")),
    ("2、付款方式：", ("payment_terms",)),
    ("甲方应在合同签订的同时提出由", ("order_signer",)),
    ("②、由甲方指定人员", ("acceptor",)),
    ("甲  方：", ("customer",)),
    ("代表人（签章）：", ("customer_rep",)),
    ("地址：", ("customer_address",)),
    ("账    号：", ("customer_bank_account",)),
    ("电    话：", ("customer_tel",)),
)
_COVER_DATE_KEYS = ("sign_yy", "sign_month", "sign_day")


def _is_blank_run(text: str) -> bool:
    return bool(text) and all(ch in _BLANK_CHARS for ch in text)


def _blank_groups(paragraph, start_offset: int = 0) -> list[list]:
    """连续的空白 run 分组（中间夹着的空 run 视为透明）。只看段落文本 `start_offset` 之后的
    run——锚文本自己里面的空格（「甲  方：」「账    号：」）不是要填的空白。"""
    groups: list[list] = []
    current: list = []
    offset = 0
    for run in paragraph.runs:
        text = run.text
        begin = offset
        offset += len(text)
        if begin < start_offset:
            continue
        if _is_blank_run(text):
            current.append(run)
        elif text == "":
            continue
        else:
            if current:
                groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _fill_groups(paragraph, keys: tuple[str, ...], *, anchor: str = "") -> int:
    """把锚文本之后的各段空白依次换成占位符。每段空白只换第一个 run，其余 run 的空格保留，
    值后面仍留一点空白，与原版「填在画线上」的观感一致。"""
    text = paragraph.text
    start = text.find(anchor) + len(anchor) if anchor and anchor in text else 0
    groups = _blank_groups(paragraph, start)
    n = 0
    for group, key in zip(groups, keys):
        group[0].text = "{{" + key + "}}"
        n += 1
    return n


def _is_cover_date(text: str) -> bool:
    stripped = text.strip()
    return (stripped.startswith("20") and "年" in stripped and "月" in stripped
            and stripped.endswith("日") and len(stripped) < 40)


def make_template(src: Path, dst: Path) -> dict[str, int]:
    from docx import Document

    doc = Document(str(src))
    placed: dict[str, int] = {}

    def note(key: str) -> None:
        placed[key] = placed.get(key, 0) + 1

    for paragraph in doc.paragraphs:
        text = paragraph.text
        stripped = text.strip()
        if _is_cover_date(text):
            n = _fill_groups(paragraph, _COVER_DATE_KEYS)
            for key in _COVER_DATE_KEYS[:n]:
                note(key)
            continue
        for anchor, keys in _BLANK_MAP:
            if stripped.startswith(anchor):
                n = _fill_groups(paragraph, keys, anchor=anchor)
                for key in keys[:n]:
                    note(key)
                if anchor == "电    话：" and paragraph.runs:
                    # 乙方电话：原版留白，从 company.yaml 带；落在最后一个 run 的末尾
                    paragraph.runs[-1].text = paragraph.runs[-1].text + "{{company_phone}}"
                    note("company_phone")
                break
        else:
            if stripped.startswith("开户银行：") and paragraph.runs:
                # 这一段是单个 run，甲乙双方的开户行连在一起；只把第一段空白换掉
                run = paragraph.runs[0]
                new, n = re.subn(r"(开户银行：)[  ]{4,}(开户银行：)",
                                 r"\1{{customer_bank}}      \2", run.text, count=1)
                if n:
                    run.text = new
                    note("customer_bank")

    dst.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dst))
    return placed


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else ROOT / "docs" / "大合同模版.docx"
    dst = Path(argv[2]) if len(argv) > 2 else ROOT / "templates" / "工程玻璃定作加工合同.docx"
    if not src.is_file():
        print(f"找不到原版合同：{src}")
        return 2
    placed = make_template(src, dst)
    print(f"已生成模板：{dst}")
    for key, n in sorted(placed.items()):
        print(f"  {{{{{key}}}}} × {n}")
    expected = {k for _a, keys in _BLANK_MAP for k in keys} | set(_COVER_DATE_KEYS) | {"customer_bank", "company_phone"}
    missing = sorted(expected - set(placed))
    if missing:
        print("没放进去的键（原版里没找到对应空白）：" + "、".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
