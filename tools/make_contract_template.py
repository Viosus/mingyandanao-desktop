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

**乙方（本厂）那几处不留在模板里**（2026-09-28 用户：软件不只给一家厂用，写死的内容不能影响
别的公司）：封面与抬头的厂名、「承揽方：」、落款「乙  方：」、乙方的地址 / 开户银行 / 账号，
一律换成 `{{company_*}}`，出合同时由本厂资料（`config/company.yaml`，按公司下发，见
`bll/company.py`）填。**按位置认，不按字认**：厂名取自「承揽方：」后面、「(以下简称」前面那一段，
再把全文里的这个名字换掉；地址 / 开户银行 / 账号取落款那一行里**第二个**标签后面的那段
（第一个是甲方的）。这里一个字都不写原版那家厂的名字。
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


def _replace_span(paragraph, start: int, end: int, repl: str) -> bool:
    """把段落文字 [start, end) 那一段换成 `repl`，**按 run 改**：第一个碰到的 run 放占位符，
    后面几个 run 里属于这一段的字删掉——各 run 的字体、下划线原样留着。"""
    pos = 0
    placed = False
    for run in paragraph.runs:
        text = run.text
        r0, r1 = pos, pos + len(text)
        pos = r1
        if r1 <= start or r0 >= end:
            continue
        a, b = max(start, r0) - r0, min(end, r1) - r0
        if not placed:
            run.text = text[:a] + repl + text[b:]
            placed = True
        else:
            run.text = text[:a] + text[b:]
    return placed


def _company_name_of(doc) -> str:
    """原版里本厂的全称：「承揽方：」后面、「(以下简称」前面那一段。"""
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if text.startswith("承揽方："):
            name = re.split(r"[(（]以下简称", text[len("承揽方："):])[0]
            return name.strip()
    return ""


def _second_label_value(paragraph, label: str) -> tuple[int, int] | None:
    """落款那一行里**第二个** `label` 后面那一段（第一个是甲方的）。返回 (起, 止) 或 None。"""
    text = paragraph.text
    first = text.find(label)
    second = text.find(label, first + len(label)) if first >= 0 else -1
    if second < 0:
        return None
    start = second + len(label)
    got = re.match(r"\s*(\S+)", text[start:])
    if got is None:
        return None
    return start + got.start(1), start + got.end(1)


def _company_placeholders(doc, note) -> None:
    """乙方（本厂）那几处换成 `{{company_*}}`。"""
    name = _company_name_of(doc)
    if name:
        for paragraph in doc.paragraphs:
            text = paragraph.text
            spans = [m.span() for m in re.finditer(re.escape(name), text)]
            for start, end in reversed(spans):          # 从后往前换，前面的位置不动
                if _replace_span(paragraph, start, end, "{{company_name}}"):
                    note("company_name")
    for paragraph in doc.paragraphs:
        stripped = paragraph.text.strip()
        for label, key in (("地址：", "company_address"), ("开户银行：", "company_word_bank_name"),
                           ("号：", "company_word_bank_account")):
            if label == "号：" and not stripped.startswith("账"):
                continue
            if label != "号：" and not stripped.startswith(label):
                continue
            span = _second_label_value(paragraph, label)
            if span and _replace_span(paragraph, span[0], span[1], "{{" + key + "}}"):
                note(key)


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

    _company_placeholders(doc, note)
    # 原版上那张厂家 logo 换成打着记号的空白占位图（2026-11-15，`bll/company_logo.py`）：模板随包发给每一家，
    # 不许带某一家的 logo；出合同时照本厂资料的 logo 换上或拿掉
    from bll.company_logo import neutralize_template

    neutralize_template(doc)
    dst.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dst))
    scrub_metadata(dst)
    return placed


def scrub_metadata(path: Path) -> None:
    """清掉从原版带过来的个人元数据（2026-09-29 发 0.10.0 前的放行审查出）。

    原版是某位同事在 WPS 里存的，`docProps/core.xml` 的作者 / 最后修改人是他的昵称，
    `custom.xml` 里有 WPS 的账号编号，`app.xml` 里有公司名——这份模板随安装包发给每一家厂，
    这些不该跟着走。只动这三份元数据，正文一个字节不碰。"""
    import zipfile

    path = Path(path)
    with zipfile.ZipFile(path) as zin:
        items = [(info, zin.read(info.filename)) for info in zin.infolist()]
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for info, data in items:
            if info.filename == "docProps/core.xml":
                text = data.decode("utf-8")
                text = re.sub(r"<dc:creator>.*?</dc:creator>", "<dc:creator></dc:creator>", text, flags=re.S)
                text = re.sub(r"<cp:lastModifiedBy>.*?</cp:lastModifiedBy>",
                              "<cp:lastModifiedBy></cp:lastModifiedBy>", text, flags=re.S)
                data = text.encode("utf-8")
            elif info.filename == "docProps/app.xml":
                text = data.decode("utf-8")
                data = re.sub(r"<Company>.*?</Company>", "<Company></Company>", text, flags=re.S).encode("utf-8")
            elif info.filename == "docProps/custom.xml":
                data = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"'
                        ' xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"/>'
                        ).encode("utf-8")
            zout.writestr(info, data)
    tmp.replace(path)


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
    expected = ({k for _a, keys in _BLANK_MAP for k in keys} | set(_COVER_DATE_KEYS)
                | {"customer_bank", "company_phone", "company_name", "company_address",
                   "company_word_bank_name", "company_word_bank_account"})
    missing = sorted(expected - set(placed))
    if missing:
        print("没放进去的键（原版里没找到对应空白）：" + "、".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
