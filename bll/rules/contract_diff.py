"""对照两份加工承揽合同：员工开的（人工）与明言大脑转出的，逐格摆差异（2026-10-16「规则学习」第 ① 件）。

用户：「现在的ai会话框里面可不可以进行我们现在的规则总结……通过发给你三份文件，然后自己总结规则」，答完拍板「这些都做吧」。
照 ALA 那一单的做法：**哪儿不一样由程序对出来（铁律 1），为什么不一样、该不该写成规则由模型判、由人拍板**。
让千问自己从两份几十行的表里找差异，容易漏，也容易把员工自己知道的事当成规则。

读法只用现成的两个解析器（对得上「自己出的合同自己的导入解析器还认得出」那条往返测试）：
- 抬头、加工要求整段、合计、定金余款：`bll/parsers/xls_contract.parse_contract`（xlrd 1.2，.xls 与 .xlsx 都认）；
- 逐片：`bll/parsers/piece_table.find_piece_table`，每张工作表都看，取有宽高的那一张（附明细的合同逐片在第二张）。

比法：
- 抬头那几格逐格比（日期按 ISO 比，写法不同不算不一样）；
- 产品名称按出现先后比（同一种写法上的差别，正是写全称那类规则要管的）；
- 逐片按编号第一行对（编号下面那一行是半径一类的备注，单独比）；对不上的那几片按先后成对摆出来——
  扫描件把字母 O 认成数字 0 的那种，就是成对摆出来的样子；
- 加工要求逐行比：比的时候去掉空白、编号（1、2、）、句末标点，分号逗号顿号一律当一种，所以
  「信义原片;精磨四边。」与「信义原片，精磨四边。」算一样；本厂资料那一段（公司名称、开户行、账号、行号）是模板印好的，不比；
- 钱与面积按 `knowledge.yaml` 的 `rule_learn` 容差比（代码层同缺省），差几分钱的四舍五入不算不一样；
- 附加计费行（粘附框按米、打孔按个……）按「共计」前面那一截名目对，比数量、单价、金额，只在一边有的各摆出来；
- 订货时间：本厂资料配了「填开单当天」、转出来那份正是今天的，单列成「程序照本厂资料填的」、不算差异
  （2026-11-02 真模型跑「优化转换规则」组10 撞到的两处：试转多出几行没价的副框、合计因此空着，对照只说合计空着，
  模型猜成「定金空着所以合计空着」；订货时间照差异报，模型劝人去改本厂资料）。

**只摆事实不下结论**：哪一处该写成规则、哪一处是员工自己知道的、哪一处归程序管，交给模型判（`PROGRAM_FACTS` 一并交回）。

**不只认合同（2026-11-01「优化转换规则」：用户要能选改哪一类单据的规则）**：订单、对账单、订货明细也用这一套读——
逐片本来就按表头文字认（`find_piece_table`，几种单据同一个读法）；抬头按标签认的那一步多认几种叫法
（客户名称 / 订货日期 / 交货日期…，`_HEAD_LABELS`），日期按 ISO 比；订货明细的加工要求在「备注」那一栏下面
（`_requirements_under`）；程序写出来的对账单面积、金额、合计是公式、文件里不存算好的值（`_formula_gaps`），
那几格一边没有值时不算不一样、在说明里写一句（另一边是员工用 Excel 存的、有值）。模块名与工具名照旧叫 contract_diff。

另外两样给别处用：`difference_lines` 把一份对照摊成一行一处差异的话（试转回归时比「草稿前 / 草稿后」：多出来的是新冒出来的、
少了的是修好了的；两次对照的 `names` 要一样）；`nearest_in` 在原件的字里给员工那一行找最像的一句（判「原件里写着的，还是员工
自己知道的」的证据，冒号后面那一截在原件里出现了也算有依据）。
纯 bll、零 Qt、不写库、不调模型。
"""

from __future__ import annotations

import difflib
import re
import sys
import unicodedata
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

#: 抬头比哪几格（`Contract` 的属性 → 叫法）。合同号不比（2026-10-23 只用订单号：纸面合同上的合同号不读，
#: 程序出的合同上那一格印的是订单号，两边本来就不是同一个东西）
HEAD_FIELDS = (("customer", "需方"), ("order_date", "订货时间"),
               ("delivery_date", "交货时间"), ("pickup_method", "提货方式"), ("project_name", "项目名称"))
#: 加工要求栏里模板印好的本厂那一段（不比）
_COMPANY_LINE = re.compile(r"^(公司名称|开户行|账\s*号|行\s*号)\s*[：:]")
#: 加工要求一行开头的编号（「1、」「2.」「３．」）
_NUMBERED = re.compile(r"^\s*\d+\s*[、.．]\s*")


@dataclass
class Piece:
    product: str
    glass_no: str          # 编号那一格的全文（下面一行可能是半径）
    height: float | None
    width: float | None
    qty: float | None
    area: float | None
    unit_price: float | None
    amount: float | None

    @property
    def no_head(self) -> str:
        return (self.glass_no or "").splitlines()[0].strip() if self.glass_no else ""

    @property
    def no_rest(self) -> str:
        return "\n".join(x.strip() for x in (self.glass_no or "").splitlines()[1:] if x.strip())


@dataclass
class ContractDoc:
    path: str
    name: str
    head: dict = field(default_factory=dict)
    products: list = field(default_factory=list)
    pieces: list = field(default_factory=list)
    requirements: list = field(default_factory=list)
    numbered: bool = False
    totals: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    ok: bool = False
    #: 文件里有公式格没存算好的值（程序写出来的对账单）：那几格读出来是空的，比的时候一边空着不算不一样
    formula_gaps: bool = False
    #: 附加计费行（「粘附框共计36.313米」「副框共计8米」这类）：[{name, qty, unit, unit_price, amount}]
    extras: list = field(default_factory=list)
    #: 逐片是哪一道读出来的：空串 = 认得出的版式；`table` = 认不出版式、按表头认的那一道（`_pieces_from_any_table`）——
    #: 录进 ERP 那边知识库「单据格式」认得出这份单据时以它为准（`from_contract._from_document`）
    read_by: str = ""
    #: 程序替人定了的几样（2026-12-12：认不出版式、按表头读的表里「1600*9000」哪个是宽哪个是高，表头没写、本厂也没定规则）。
    #: 录进 ERP 之前要人逐行核对（`from_contract` 记成 `guessed`，`scan_review.needs_review` 认它）
    guessed: list = field(default_factory=list)


def _fold(text) -> str:
    """比字用：全角半角归一、去掉所有空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def line_key(line: str) -> str:
    """加工要求一行的比较键：去空白、去开头编号、分号逗号顿号当一种、去句末标点。"""
    text = _NUMBERED.sub("", unicodedata.normalize("NFKC", str(line or "")))
    text = re.sub(r"\s+", "", text).lstrip("·•")       # 员工合同有用「·」打头的（2026-10-16 比对组）
    text = re.sub(r"[;；,，、]", "，", text)
    return text.rstrip("，。.;；")


def _requirements(text: str) -> tuple[list[str], bool]:
    """加工要求整段 → 一行一条（去掉「加工要求：」那个标题、本厂那一段、空行）；回 (行, 有没有编号)。"""
    lines: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if _COMPANY_LINE.match(line):
            continue
        if re.match(r"^加工要求\s*[：:]?\s*$", line):
            continue
        line = re.sub(r"^加工要求\s*[：:]\s*", "", line)
        # 扫描件、截图排成格子后，竖着排的条号被单独认成一行（「8 7 6 5 4 3 2 1」「9」），条号后面那半句只剩「、钢化：…」
        # （2026-12-12 截图实见）：只有数字和标点的一行不要，打头落单的顿号逗号去掉
        line = re.sub(r"^[、，,；;]+\s*", "", line)
        if line and re.search(r"[^\d\s\W]", line):
            lines.append(line)
    return lines, any(_NUMBERED.match(x) for x in lines)


def _is_pdf(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def _read_pdf_contract(path: str, doc: ContractDoc) -> ContractDoc:
    """厂里合同打印 / 另存成的 PDF（有文字层）：同导入那条路的 `pdf_contract` 读抬头、逐片、加工要求、合计。

    2026-10-16 比对组：四份员工合同三份是 Excel 另存的 PDF，对照原先只认 .xls / .xlsx，交回一句「读不出来（出了意外错误）」，
    规则学习那一组就只能自己从两份文件里找差异。扫描件没有文字层，照实说对照不了。"""
    from bll.parsers import pdf_contract

    try:
        is_contract = pdf_contract.is_contract_pdf(path)
        contract, rows = pdf_contract.contract_and_rows(path) if is_contract else (None, [])
    except Exception as exc:  # noqa: BLE001 - 读不出就说读不出
        from bll import errtext

        doc.notes.append(f"「{doc.name}」读不出来（{errtext.said(exc)}）。")
        return doc
    if contract is None:
        doc.notes.append(f"「{doc.name}」是 PDF，但读不出厂里那种加工承揽合同的字（扫描件没有文字层，或者不是这种合同），"
                         "对照不了。")
        return doc
    doc.head = {key: str(getattr(contract, key, "") or "").strip() for key, _zh in HEAD_FIELDS}
    doc.requirements, doc.numbered = _requirements(contract.requirements_text)
    doc.pieces = [Piece(product=r.product_config, glass_no=r.glass_no, height=r.height_mm, width=r.width_mm,
                        qty=r.qty, area=r.total_area_m2, unit_price=r.unit_price, amount=r.amount) for r in rows]
    qty = [r.qty for r in rows if r.qty is not None]
    doc.totals = {"合计数量": sum(qty) if rows and len(qty) == len(rows) else None,
                  "合计面积": contract.total_area_m2, "合计金额": contract.total_amount,
                  "预付定金": contract.deposit, "应结算货款": contract.balance_due}
    if not rows:
        doc.notes.append(f"「{doc.name}」里没读出逐片明细。")
    doc.products = list(dict.fromkeys(p.product for p in doc.pieces if str(p.product or "").strip()))
    doc.ok = True
    return doc


#: 认得出是什么、但不是能按格子读的单据（照实说是什么，不去试 xlrd）
_NOT_DOCUMENT_ZH = {"image": "是图片", "drawing": "是 CAD 图纸，不是合同", "pptx": "是 PowerPoint，不是合同"}


def _xlrd_opens(path: str) -> bool:
    try:
        import xlrd

        book = xlrd.open_workbook(path, on_demand=True)
    except Exception:  # noqa: BLE001 - 打不开就换一条路读
        return False
    try:
        book.release_resources()
    except Exception:  # noqa: BLE001 - 收不掉不要紧
        pass
    return True


@contextmanager
def as_workbook(path: str | Path, name: str = ""):
    """(工作簿路径, 读不出时那一句)：xlrd 打得开的 .xls / .xlsx 原样交回；Word、RTF、网页表格改名的假 Excel、Excel 2003 XML、
    CSV、文本、xlrd 打不开的 .xlsx 摆成格子写一份临时工作簿交回（`bll/parsers/any_grid`），用完删掉；图片、CAD 图纸、
    认不出的文件交回 None 和一句是什么（2026-12-12 用户「已制合同的读取读不了 word 文档」）。**看内容，不看后缀。**
    PDF 不走这里（`read_contract` 先分出去）。"""
    import gc
    import shutil
    import tempfile

    from bll.formats.sniff import sheet_format, sniff
    from bll.parsers import any_grid

    p = str(path)
    shown = name or Path(p).name
    got = sniff(p)
    if got.kind == "sheet" and sheet_format(p, got) in ("xls", "xlsx") and _xlrd_opens(p):
        yield p, ""
        return
    if got.kind in _NOT_DOCUMENT_ZH:
        yield None, f"「{shown}」{_NOT_DOCUMENT_ZH[got.kind]}，按格子读不出合同的字。"
        return
    if got.kind not in any_grid.GRID_KINDS:
        yield None, f"「{shown}」读不出来（{got.why.rstrip('。') or '认不出是什么文件'}）。"
        return
    sheets, why = any_grid.grids_of(p, got.kind)
    if not sheets:
        yield None, (why or f"「{shown}」里没读出字。").replace(f"「{Path(p).name}」", f"「{shown}」")
        return
    tmp = Path(tempfile.mkdtemp(prefix="erpf_contract_"))
    try:
        out = any_grid.write_book(sheets, tmp / f"{Path(p).stem or '合同'}.xlsx")
        yield str(out), ""
    finally:
        gc.collect()          # 读法里 xlrd 的工作簿攥着文件句柄，不先收掉 Windows 上临时目录删不掉
        shutil.rmtree(tmp, ignore_errors=True)


def read_contract(path: str | Path, name: str = "") -> ContractDoc:
    """读一份合同（加工承揽合同、订单、对账单、Word 大合同、别家的模板都行）：.xls / .xlsx / 厂里合同另存成的 PDF（有文字层），
    以及 Word（.docx / .doc / .wps）、RTF、网页表格改名的假 Excel、Excel 2003 XML、CSV（摆成临时工作簿再读，`as_workbook`），
    压缩包（里面的单据一份一份读，`_read_archive`）。永不抛：读不出在 notes 里说。"""
    path = str(path)
    doc = ContractDoc(path=path, name=name or Path(path).name)
    if _is_pdf(path):
        _read_pdf_contract(path, doc)
        if doc.pieces:
            return doc
        # 不是厂里那种加工承揽合同的 PDF（Word 大合同打成的、别家的模板）：有文字层的页照原样摆成格子再读（零模型）
        laid = _read_pdf_laid_out(path, ContractDoc(path=path, name=doc.name))
        if laid.pieces or (not doc.ok and laid.ok and _has_content(laid)):
            return laid
        if not doc.ok and not laid.ok and laid.notes:
            return laid                         # 第几页是扫描件、页数太多：比「读不出厂里那种合同」说得准
        return doc
    from bll import archive

    if archive.kind_of(path):
        return _read_archive(path, doc)
    with as_workbook(path, doc.name) as (book, why):
        if book is None:
            doc.notes.append(why)
            return doc
        doc.path = book
        try:
            _read_book(doc)
        finally:
            doc.path = path
        if book != path and doc.ok and not _has_content(doc):
            # 摆成格子的那几种（Word、文本…）一样合同上的东西都没读出：不当读成了（一份纯文本、一张空白的表）
            doc.ok = False
            doc.notes = [f"「{doc.name}」里没读出合同的内容。"]
    return doc


def _has_content(doc: ContractDoc) -> bool:
    return bool(doc.pieces or any(str(v or "").strip() for v in doc.head.values()) or doc.requirements
                or any(v is not None for v in doc.totals.values()))


#: 照原样摆成格子最多读几页（合同那几页加附着的明细；再长的多半不是一份合同）
_LAID_OUT_PAGES = 20


def _read_pdf_laid_out(path: str, doc: ContractDoc) -> ContractDoc:
    """PDF 有文字层的页照「照原样排版」那条路摆成格子（`bll/formats/pdf_excel`，`scan_vision` 关着：**零模型**），
    写一份临时工作簿再按 `_read_book` 读。有一页是扫描件（这里不认图）、页数超过 `_LAID_OUT_PAGES` 就不读——
    读一半当整份是一张少了玻璃的单子；扫描件交给录进 ERP 那条路（`bll/erp_api/from_contract._scan_as_doc`，那边认图）。"""
    import gc
    import shutil
    import tempfile

    from bll.formats import pdf_excel
    from bll.formats.pdf_rotate import page_count

    total = page_count(path)
    if total > _LAID_OUT_PAGES:                 # 先数页：长的那种（380 页的任务单）别先摆出 20 页再说不读
        doc.notes.append(f"「{doc.name}」有 {total} 页，超过 {_LAID_OUT_PAGES} 页，没有读。")
        return doc
    try:
        params = dict(pdf_excel.load_params())
        params["scan_vision"] = False
        params["max_pages"] = _LAID_OUT_PAGES
        pages, total, fail, _stopped = pdf_excel.read_pdf(path, params)
        if fail or not pages:
            doc.notes.append(f"「{doc.name}」{(fail or '一页都没有。').rstrip('。')}。")
            return doc
        if int(total or 0) > len(pages):
            doc.notes.append(f"「{doc.name}」有 {total} 页，超过 {_LAID_OUT_PAGES} 页，没有读。")
            return doc
        # 扫描页（没认、整页贴图），以及认过字的扫描页（`vision` 写着模型名）——这里是零模型那一道，都不收
        scans = [i for i, g in enumerate(pages, start=1)
                 if getattr(g, "picture_why", "") == "scan" or getattr(g, "vision", "")]
        if scans:
            doc.notes.append(f"「{doc.name}」第 {'、'.join(str(i) for i in scans)} 页是扫描件，按字读不出。")
            return doc
        wb, _stats = pdf_excel.build_workbook(pages, params)
    except Exception as exc:  # noqa: BLE001 - 摆不成就说读不出（细节进日志）
        from bll import errtext

        print(f"[contract_diff] PDF 照原样摆成格子没成 {doc.name}: {exc!r}", file=sys.stderr, flush=True)
        doc.notes.append(f"「{doc.name}」读不出来（{errtext.said(exc)}）。")
        return doc
    tmp = Path(tempfile.mkdtemp(prefix="erpf_contract_"))
    try:
        out = tmp / f"{Path(path).stem or '合同'}.xlsx"
        wb.save(str(out))
        doc.path = str(out)
        _read_book(doc)
    finally:
        doc.path = path
        gc.collect()
        shutil.rmtree(tmp, ignore_errors=True)
    return doc


def _read_archive(path: str, doc: ContractDoc) -> ContractDoc:
    """压缩包：里面的文件一份一份照 `read_contract` 读（零模型）。只有一份读得出逐片明细就是它；几份都读得出不替人挑，
    照实说是哪几份；一份都没有逐片、只有一份读得出合同的，交回那一份（它自己会说没读出逐片明细）。包里再套的包不再往下读。"""
    from bll import archive

    exp = archive.expand_paths([path], names={path: doc.name})
    if path in exp.failed:
        doc.notes.append(exp.failed[path])
        return doc
    members = [f for f in exp.files if f != path]
    readable: list[ContractDoc] = []
    notes: list[str] = []
    for member in members:
        shown = f"{doc.name}／{Path(member).name}"
        if archive.kind_of(member):
            notes.append(f"「{shown}」是压缩包里再套的压缩包，没有再往下读。")
            continue
        sub = read_contract(member, shown)
        if sub.ok:
            readable.append(sub)
        else:
            notes.extend(sub.notes[:1])
    with_pieces = [d for d in readable if d.pieces]
    if len(with_pieces) == 1:
        return with_pieces[0]
    if len(with_pieces) > 1:
        names = "、".join(f"「{Path(d.name).name}」" for d in with_pieces)
        doc.notes.append(f"压缩包「{doc.name}」里有 {len(with_pieces)} 份读得出逐片明细的单据（{names}），没有替你挑哪一份。")
        return doc
    if len(readable) == 1:
        return readable[0]
    if not members:
        doc.notes.append(f"压缩包「{doc.name}」里没有文件。")
    else:
        doc.notes.append(f"压缩包「{doc.name}」里没有读得出逐片明细的合同。")
        doc.notes.extend(notes[:3])
    return doc


def _read_book(doc: ContractDoc) -> None:
    """一份 xlrd 打得开的工作簿（`doc.path`）读成合同。读不出在 notes 里说。"""
    path = doc.path
    try:
        import xlrd

        from bll.parsers.piece_table import find_piece_table
        from bll.parsers.xls_contract import parse_contract

        contract = parse_contract(path)
        book = xlrd.open_workbook(path)
    except Exception as exc:  # noqa: BLE001 - 读不出就说读不出，不让调用方崩
        from bll import errtext

        doc.notes.append(f"「{doc.name}」读不出来（{errtext.said(exc)}）。")
        return
    doc.head = {key: str(getattr(contract, key, "") or "").strip() for key, _zh in HEAD_FIELDS}
    doc.requirements, doc.numbered = _requirements(contract.requirements_text)
    # 每一张写着逐片尺寸的工作表都算（2026-12-07 用户第 10 条：多工作表的单据要读全；原先只留行数最多的那一张）：
    # 后一张每一行（编号 + 高 + 宽 + 数量）前面都见过的是同一批货的另一种写法（合同那张逐片列了、明细又列一遍），不再算
    taken: list = []
    seen_rows: Counter = Counter()
    for i in range(book.nsheets):
        try:
            table = find_piece_table(book.sheet_by_index(i))
        except Exception:  # noqa: BLE001 - 一张表读不出就看下一张
            continue
        if table is None or not table.rows:
            continue
        sized = [r for r in table.rows if r.height_mm is not None or r.width_mm is not None]
        if not sized:
            continue
        sig = Counter((_fold(r.glass_no), r.height_mm, r.width_mm, r.qty) for r in sized)
        if seen_rows and not (sig - seen_rows):
            continue
        seen_rows += sig
        taken.append((table, sized))
    if taken:
        doc.pieces = [Piece(product=r.product_config, glass_no=r.glass_no, height=r.height_mm, width=r.width_mm,
                            qty=r.qty, area=r.total_area_m2, unit_price=r.unit_price, amount=r.amount)
                      for _table, rows in taken for r in rows]
        # 几张表的合计相加；有一张没写那一格就整格不给（不拿一张的合计当全部）
        doc.totals = {"合计数量": _sum_all(t.total_qty for t, _r in taken),
                      "合计面积": _sum_all(t.total_area_m2 for t, _r in taken),
                      "合计金额": _sum_all(t.total_amount for t, _r in taken)}
    else:
        doc.totals = {"合计数量": None, "合计面积": contract.total_area_m2, "合计金额": contract.total_amount}
        doc.notes.append(f"「{doc.name}」里没读出逐片明细（只有按价档写的表体，或者表体是空的）。")
    # 合同表上写着的合计为准；逐片取自好几张工作表、几张的合计加得出来时，第一张的合计只管它自己那一张，不拿它顶（2026-12-07）
    summed = len(taken) > 1
    if contract.total_area_m2 is not None and not (summed and doc.totals.get("合计面积") is not None):
        doc.totals["合计面积"] = contract.total_area_m2
    if contract.total_amount is not None and not (summed and doc.totals.get("合计金额") is not None):
        doc.totals["合计金额"] = contract.total_amount
    doc.totals["预付定金"] = contract.deposit
    doc.totals["应结算货款"] = contract.balance_due
    products = [p.product for p in doc.pieces] or [r.product_config for r in contract.price_rows]
    doc.products = list(dict.fromkeys(x for x in products if str(x or "").strip()))
    _fill_from_cells(doc)
    for key in ("order_date", "delivery_date"):
        if _blank_date(doc.head.get(key)):
            doc.head[key] = ""
    doc.extras = [{"name": str(e.name or "").strip(), "qty": e.qty, "unit": str(e.unit or ""),
                   "unit_price": e.unit_price, "amount": e.amount} for e in contract.extra_rows if str(e.name or "").strip()]
    seen = {_extra_key(e["name"]) for e in doc.extras}
    # 附加计费每一张表都看（合同那张没写、写在明细那张的也收，2026-12-07）；同一个名目只收一次
    for grid in _grids_of(doc.path):
        for e in _extras_from_cells(grid):
            if _extra_key(e["name"]) not in seen:
                seen.add(_extra_key(e["name"]))
                doc.extras.append(e)
    if _formula_gaps(doc.path):
        doc.formula_gaps = True
        doc.notes.append(f"「{doc.name}」里有公式格没存算好的值，面积、金额、合计这几格一边空着的没比。")
    if not doc.pieces:
        # 认得出的几种版式都没读出逐片：先按位置读（照原样排版抄出来的表），再按表头认（别家的模板、Word 大合同，2026-12-12）
        got = _pieces_from_cells(doc.path)
        if not got:
            got = _pieces_from_any_table(doc)
            doc.read_by = TABLE_READ if got else ""
        if got:
            doc.pieces = got
            doc.notes = [x for x in doc.notes if "没读出逐片明细" not in x]
            doc.products = list(dict.fromkeys(x for x in [p.product for p in got] + list(doc.products)
                                              if str(x or "").strip()))
    _fill_by_arithmetic(doc)
    try:
        book.release_resources()
    except Exception:  # noqa: BLE001 - 收不掉不要紧
        pass
    doc.ok = True


#: 按算术认出来的数量、单价（`_fill_by_arithmetic`）怎么说（`ContractDoc.guessed`：录之前人逐行核对）
GUESSED_BY_SUM = "按算式认的数"


def _near(a: float, b: float, rel: float, floor: float) -> bool:
    return abs(a - b) <= max(floor, abs(b) * rel)


def _row_solutions(h: float, w: float, rest: list, qty, area, price, amount) -> set:
    """一行里（宽高以外的那几个数）数量、面积、单价、金额各是哪一个，凡是算得通的组合都交回 {(数量, 面积, 单价, 金额)}：
    面积 ≈ 宽 × 高 × 数量（单据上常留两位）、金额 ≈ 面积 × 单价（拿印着的面积或没取整的面积乘都算）。已经认出的那几样照它、不再找。
    数量没认出时，只有面积或「单价 × 面积 = 金额」对得上才算认出了。"""
    out: set = set()
    ints = {n for n in rest if 1 <= n < 100000 and n == int(n)}
    for q in ([qty] if qty is not None else sorted(ints)):
        exact = h * w * float(q) / 1e6
        if area is not None:
            areas = [area] if qty is not None or _near(exact, area, 0.002, 0.006) else []
        else:
            areas = [a for a in rest if a != q and _near(exact, a, 0.002, 0.006)] or [None]
        for a in areas:
            bases = [b for b in (a, exact) if b]
            taken = {q, a}
            ps = [price] if price is not None else [n for n in rest if n > 0 and n not in taken]
            ms = [amount] if amount is not None else [n for n in rest if n > 0 and n not in taken]
            pairs = {(pp, mm) for pp in ps for mm in ms
                     if pp != mm and any(_near(b * float(pp), float(mm), 0.002, 0.05) for b in bases)}
            if pairs:
                out |= {(q, a, pp, mm) for pp, mm in pairs}
            elif qty is not None or a is not None:      # 数量是认出的、或面积对得上：单价金额认不出照原样
                out.add((q, a, price, amount))
    return out


def _fill_by_arithmetic(doc: ContractDoc) -> None:
    """逐片读出来了、数量 / 面积 / 单价 / 金额哪一格是空的：回到那一行，在没认出表头的那几格里找**算得通**的数（2026-12-12
    截图、照片实见：照原样排出来的表，「数量（块）」「面积（㎡）」「含税单价」这种两行的表头被认丢了、「单价」写在高一行，
    数都在格子里，列认不出）。怎么算见 `_row_solutions`；**一样只有一个值算得通才填**，数字一个不编（铁律 3：数是单据上印着的，
    程序只认它是哪一样），填了记 `GUESSED_BY_SUM`，录之前人逐行核对。"""
    todo = [p for p in doc.pieces if p.height and p.width
            and (p.qty is None or p.area is None or p.unit_price is None or p.amount is None)]
    if not todo:
        return
    rows = [[_number(x) for x in row] for grid in _grids_of(doc.path) for row in grid]
    used: set = set()
    filled = False
    for p in todo:
        h, w = float(p.height), float(p.width)
        must = [float(v) for v in (h, w, p.qty, p.area, p.unit_price, p.amount) if v is not None]
        at = next((i for i, row in enumerate(rows) if i not in used
                   and all(any(n is not None and abs(n - v) < 1e-6 for n in row) for v in must)), None)
        if at is None:
            continue
        used.add(at)
        rest = [n for n in rows[at] if n is not None]
        for v in (h, w):                    # 宽、高那两格不当候选
            k = next((k for k, n in enumerate(rest) if abs(n - v) < 1e-6), None)
            if k is not None:
                del rest[k]
        old = (p.qty, p.area, p.unit_price, p.amount)
        sols = _row_solutions(h, w, rest, p.qty, None if p.area is None else float(p.area),
                              p.unit_price, None if p.amount is None else float(p.amount))
        got = []
        for k, have in enumerate(old):
            vals = {s[k] for s in sols}
            got.append(vals.pop() if have is None and len(vals) == 1 else have)
        if got[0] is not None and got[0] == int(got[0]):
            got[0] = int(got[0])
        if tuple(got) != old:
            p.qty, p.area, p.unit_price, p.amount = got
            filled = True
    if filled and GUESSED_BY_SUM not in doc.guessed:
        doc.guessed.append(GUESSED_BY_SUM)


def _sum_all(values) -> float | None:
    """几张表的同一格相加；有一张是 None 就回 None（缺一张的合计不当全部）。"""
    got = list(values)
    if not got or any(v is None for v in got):
        return None
    total = sum(float(v) for v in got)
    return round(total, 6)


# ---------------------------------------------------------------- 按格子位置补读（照原样排版抄出来的那种表）

_STOP_WORDS = ("公司名称", "开户行", "账号", "账", "行号", "备注", "以下为空白")


def _grids_of(path: str) -> list[list[list[str]]]:
    """每一张工作表的格子（字）。读不出回 []。"""
    try:
        from bll.check.table_read import read_grids
        from bll.formats.sniff import sheet_format

        grids = read_grids(path, fmt=sheet_format(path))
    except Exception:  # noqa: BLE001 - 补读不成就算了，原来读出的照用
        return []
    return [g[1] for g in grids]


def _pieces_from_cells(path: str) -> list[Piece]:
    """按位置读逐片（照原样抄出来的那种表：「高度(mm) 宽度W(mm)」挤在一格里，按表头认不出列）：表头那一行有「编号」，
    下面每一行编号那一格有字、右边跟着六个数，就照厂里单据的列序读成 高、宽、数量、面积、单价、金额；
    「产品名称：」那一行管到下一个为止。凑不齐六个数的行（价档汇总、小计、合计）不算。"""
    out: list[Piece] = []
    for grid in _grids_of(path):
        head = next(((r, c) for r, row in enumerate(grid) for c, x in enumerate(row) if _fold(x) == "编号"), None)
        if head is None:
            continue
        hr, nc = head
        product = ""
        for row in grid[hr + 1:]:
            first = next((str(x).strip() for x in row if str(x).strip()), "")
            got = re.match(r"^产品名称\s*[：:]\s*(.+)$", first)
            if got:
                product = got.group(1).strip()
                continue
            no = str(row[nc]).strip() if nc < len(row) else ""
            if not no or _money(no) is not None and re.fullmatch(r"[\d.,]+", no):
                continue
            nums = []
            for x in row[nc + 1:]:
                if not _fold(x):
                    continue
                v = _money(x)
                if v is None or not re.fullmatch(r"[¥￥]?[\d,]+(?:\.\d+)?", _fold(x)):
                    continue
                nums.append(v)
            if len(nums) < 6:
                continue
            h, w, q, area, price, amount = nums[-6:]
            out.append(Piece(product=product, glass_no=no, height=h, width=w, qty=q, area=area,
                             unit_price=price, amount=amount))
    return out


# ---------------------------------------------------------------- 按表头认（认不出版式的那一道，2026-12-12）
#
# 用户：「确认一下是否任何模板的合同都能读取，而不是只能读几种」。上面两道（`find_piece_table` 认厂里那几种表头、
# `_pieces_from_cells` 认照原样排版抄出来的表）都要一列「编号」、高宽分两列；别家的模板、Word 大合同（「序号 | 产品结构配置 |
# 产品尺寸范围 1600*9000 | 数量 | 单价 | 总价」）一行都读不出。这一道借报价那一份按表头认列的读法（`bll/quote/grid_items.read_table`：
# 几十种表头叫法、尺寸合在一格、配置往下带、合计小计不算——同一张表怎么读只此一份），只在这里多认价钱那两列。

#: 单价、金额两列的叫法（表头去掉括号单位之后含这几个字；报价那一份不读价，只在合同读法里认）
_PRICE_HEADS = ("单价", "价格", "含税价", "报价")
_AMOUNT_HEADS = ("金额", "总价", "合价", "总额", "货款")
#: 表头上写着平米的「数量」（大合同「数量(M2)」）：是片数还是面积，照这一张表的金额对得上哪一种定
_M2_HEAD_RE = re.compile(r"㎡|[mM]\s*[2²]|平方|平米")
#: Word 大合同（`templates/大合同.docx`）那张表：「产品结构配置」+「产品尺寸 范围(mm)」。尺寸那一格 `exports_big_contract`
#: 照员工那份写成「高*宽」，读回来同样摆（打成 PDF 时「产品尺寸」「范围(mm)」拆在两行，所以两样都只认开头那几个字）
BIG_CONTRACT_HEADS = ("产品结构配置", "产品尺寸")
#: 程序替人定的那一样怎么说（`ContractDoc.guessed`）
GUESSED_SIZE_ORDER = "尺寸先后"
#: `ContractDoc.read_by`：按表头认的那一道读出来的
TABLE_READ = "table"


def _named_grids(path: str) -> list[tuple[str, list[list[str]]]]:
    try:
        from bll.check.table_read import read_grids
        from bll.formats.sniff import sheet_format

        return [(str(t[0] or ""), t[1]) for t in read_grids(path, fmt=sheet_format(path))]
    except Exception:  # noqa: BLE001 - 读不出就算了
        return []


def _number(text) -> float | None:
    t = str(text or "").replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").strip()
    got = re.fullmatch(r"-?\d+(?:\.\d+)?", t) or re.match(r"^-?\d+(?:\.\d+)?(?=\s*(?:元|㎡|片|块|件|mm|$))", t)
    return float(got.group(0)) if got else None


def _size_flip(table, heads: list[str]) -> tuple[bool, bool]:
    """(合在一格的「a*b」要不要对调成前高后宽, 是不是程序替人定的)。`read_table` 照「前宽后高」摆（表头写「高×宽」的已经反过来）。
    表头写了宽高的照表头；Word 大合同那一列照写它的那一份（前高后宽）；别的照本厂「没标宽高的尺寸照书写先后」那条规则
    （`bll/quote/size_order.written_first`，同报价、转合同那一份）；本厂没定规则就照「前宽后高」、记成程序替人定的。"""
    c = table.cols.get("size")
    if c is None or not any(r.from_size_cell for r in table.rows):
        return False, False
    head = _fold(heads[c] if c < len(heads) else "")
    if re.search(r"[宽高]", head):
        return False, False
    if head.startswith(BIG_CONTRACT_HEADS[1]) and any(_fold(h).startswith(BIG_CONTRACT_HEADS[0]) for h in heads):
        return True, False
    from bll.quote.size_order import written_first

    first = written_first()
    if first:
        return first == "height", False
    return False, True


def _pieces_from_any_table(doc: ContractDoc) -> list[Piece]:
    """按表头认列读逐片（见上面那段）。几张工作表逐行一样的只算一份；读不出回 []。"""
    from bll.quote import grid_items as gi

    out: list[Piece] = []
    seen: Counter = Counter()
    for _sheet, grid in gi.with_headers(_named_grids(doc.path)):
        table = gi.read_table(grid)
        if table is None or not table.rows:
            continue
        rows = [["" if c is None else str(c).strip() for c in row] for row in grid]
        width = max(len(r) for r in rows[table.top:table.top + table.span])
        heads = [" ".join(r[c] for r in rows[table.top:table.top + table.span] if c < len(r) and r[c]) for c in range(width)]
        roles = [gi.role_of(h) for h in heads]

        def first_col(words, skip=()):
            return next((c for c, h in enumerate(heads)
                         if c not in skip and roles[c] in ("", "remark") and any(w in gi.head_word(h) for w in words)), None)

        price_c = first_col(_PRICE_HEADS)
        amount_c = first_col(_AMOUNT_HEADS, skip=(price_c,))
        counts = [c for c, r in enumerate(roles) if r == "qty"]
        m2 = [c for c in counts if _M2_HEAD_RE.search(heads[c])]
        plain = [c for c in counts if c not in m2]
        qty_c = plain[0] if plain else None
        area_c = table.cols.get("area", m2[0] if (m2 and plain) else None)
        either_c = m2[0] if (m2 and not plain) else None
        flip, guessed = _size_flip(table, heads)

        def cell(gr, c):
            return gr.cells[c] if c is not None and c < len(gr.cells) else ""

        got: list[Piece] = []
        from_row: list = []               # 每一片是哪一行读出来的（跳过的合计行不在里面）
        as_qty = as_area = 0
        for gr in table.rows:
            if gr.width is None and gr.height is None and not gr.config and not gr.no:
                continue                  # 没写名目的合计行（「| | 12 | 2.3252 | | 348.78」）：没尺寸、没配置、没编号的不是一片
            w, h = gr.width, gr.height
            if flip and gr.from_size_cell:
                w, h = h, w
            price, amount = _number(cell(gr, price_c)), _number(cell(gr, amount_c))
            qty = gr.qty if qty_c is None and either_c is None else None
            if qty_c is not None:
                v = _number(cell(gr, qty_c))
                qty = int(v) if v is not None and v == int(v) and v > 0 else None
            area = _number(cell(gr, area_c)) if area_c is not None else (float(gr.area) if gr.area is not None else None)
            if either_c is not None:
                v = _number(cell(gr, either_c))
                if v is not None and None not in (w, h, price, amount):
                    tol = max(0.05, abs(amount) * 0.005)
                    as_qty += abs(float(w) * float(h) / 1e6 * v * price - amount) <= tol
                    as_area += abs(v * price - amount) <= tol
            got.append(Piece(product=gr.config, glass_no=gr.no, height=float(h) if h is not None else None,
                             width=float(w) if w is not None else None, qty=qty, area=area, unit_price=price,
                             amount=amount))
            from_row.append(gr)
        if either_c is not None:
            # 「数量(M2)」：金额对得上「宽×高×它×单价」的是片数，对得上「它×单价」的是面积；分不出照表头当面积（片数空着、不编）
            for gr, piece in zip(from_row, got):
                v = _number(cell(gr, either_c))
                if as_qty > as_area:
                    piece.qty = int(v) if v is not None and v == int(v) and v > 0 else None
                else:
                    piece.area = v
        sig = Counter((_fold(p.glass_no), p.height, p.width, p.qty) for p in got)
        if not got or (seen and not (sig - seen)):
            continue
        seen += sig
        out.extend(got)
        if guessed and GUESSED_SIZE_ORDER not in doc.guessed:
            doc.guessed.append(GUESSED_SIZE_ORDER)
    return out


def _money(text: str):
    got = re.search(r"([\d,]+(?:\.\d+)?)", str(text or "").replace("¥", "").replace("￥", ""))
    if not got:
        return None
    try:
        return float(got.group(1).replace(",", ""))
    except ValueError:
        return None


def _right_number(row: list[str], c: int):
    for cell in row[c + 1:]:
        if _fold(cell):
            return _money(cell)
    return None


#: 附加计费行一格的写法：「粘附框共计36.313米」「成品打孔共计36个」（`xls_contract` 认的是单价列写着「45元/米」的那种；
#: 单价、金额都空着的认不出——程序转出来的合同上多出一行没价的附加计费时正是这样，2026-11-02 真模型跑组10 撞到）
_EXTRA_RE = re.compile(r"^(?P<name>.+?)共计\s*(?P<qty>[\d,]+(?:\.\d+)?)\s*(?P<unit>米|个|㎡|平方米|片|套|块|根|处)?")
_EXTRA_PRICE_RE = re.compile(r"([\d,]+(?:\.\d+)?)\s*元\s*/\s*(米|个|㎡|平方米|片|套|块|根|处)")


def _extras_from_cells(grid: list[list[str]]) -> list[dict]:
    """合同那一张表上的附加计费行（一行开头那一格是「××共计N米」）。读到「合计」「付款方式」那一行为止。"""
    out: list[dict] = []
    for row in grid or []:
        cells = [str(x).strip() for x in row if str(x).strip()]
        if not cells:
            continue
        first = _fold(cells[0])
        if first.startswith(("合计", "付款方式", "备注")):
            break
        got = _EXTRA_RE.match(first)
        if not got or first.startswith(("产品名称", "小计")):
            continue
        price = amount = None
        for cell in cells[1:]:
            hit = _EXTRA_PRICE_RE.search(_fold(cell))
            if hit:
                price = _money(hit.group(1))
            elif re.fullmatch(r"[¥￥]?[\d,]+(?:\.\d+)?", _fold(cell)):
                amount = _money(cell)
        out.append({"name": cells[0], "qty": _money(got.group("qty")), "unit": got.group("unit") or "",
                    "unit_price": price, "amount": amount})
    return out


def _blank_date(value) -> bool:
    """模板上没填的日期那一格：「年    月    日 （自收到定金之日起）…」——年月日前面一个数都没有。
    原样当值比，对照里就成了「交货时间：人工 2026-11-15，试转 年 月 日 （自收到定金之日起）…」（2026-11-02 真模型跑组10）。"""
    return bool(re.match(r"^\s*年\s*月\s*日", str(value or "")))


def _extra_key(name: str) -> str:
    """附加计费行按名目对（「共计」前面那一截：粘附框、成品打孔）。"""
    return _fold(re.split(r"共计", str(name or ""), maxsplit=1)[0])


#: 抬头那几格的几种叫法（加工承揽合同写「需方」，订单、对账单、订货明细写「客户名称」…）。只补原来没读出的
_HEAD_LABELS = (("customer", (r"需\s*方", r"客户名称", r"客\s*户", r"购货单位",
                              # 别家的模板、Word 大合同（2026-12-12）：「定作方：鹏升建设集团有限公司 (以下简称"甲方")」；
                              # 甲方也可能写的是本厂自己，是本厂的不收（`_party`）。「委托方 / 委托单位」不认：外协单上写的是本厂
                              # （「委托单位：锦绣前程…」），本厂资料没配的机器上认不出是本厂
                              r"定\s*作\s*方", r"甲\s*方", r"订货单位", r"订\s*货\s*方", r"购\s*买\s*方", r"买\s*方",
                              r"采\s*购\s*方")),
                ("order_date", (r"订货时间", r"订货日期", r"下单日期", r"下单时间", r"订单日期", r"签订日期", r"签订时间")),
                ("delivery_date", (r"交货时间", r"交货日期", r"交\s*期", r"交货期", r"送货日期")),
                ("project_name", (r"项目名称", r"工程名称")))
#: 「(以下简称"甲方")」这一截与落款里的「（盖章）」不是名字
_ALIAS_TAIL_RE = re.compile(r"\s*[（(]\s*(?:以下简称|下称|简称)[^）)]*[）)]?\s*$")
_SEAL_TAIL_RE = re.compile(r"\s*[（(]\s*(?:盖章|公章|签字|签章|盖公章|签字盖章)\s*[）)]\s*$")
#: 抄出来的「合计—(人民币)：RMB  227757.32 元，其中增值税…」（Word 大合同那一行是一整句，不在「金额」那一列）
_PROSE_TOTAL_RE = re.compile(r"合\s*计[^0-9\n]{0,24}?(?:RMB|人民币|[¥￥])?\s*([\d,]+(?:\.\d+)?)\s*元")
#: Word 大合同「√方式1：甲方自提…」「√方式2乙方负责送货…」
_WAY_TICK_RE = re.compile(r"^√\s*方式\s*\d\s*[：:]?(.*)$", re.S)


def _own_company(value: str) -> bool:
    """这个名字是不是本厂自己（本厂资料的厂名包在里面，或者正是简称）。本厂资料读不出就当不是。
    厂名后半截被章盖住、只认出前面一长截的（2026-12-12 照片实见「锦绣前程玻璃有限责」）也算：前缀至少占厂名六成。"""
    from bll import company

    got = company.bare(value)
    if not got:
        return False
    names = company.own_marks(("name",))
    shorts = company.own_marks(("short_name",))
    return (any(n in got or (n.startswith(got) and len(got) >= max(4, 0.6 * len(n))) for n in names)
            or got in shorts)


def _party(value: str) -> str:
    """需方那一格的值：去掉「(以下简称…)」「（盖章）」；空的、只剩标点的、另一个标签（「单 位：」）、本厂自己，回空串。"""
    text = _SEAL_TAIL_RE.sub("", _ALIAS_TAIL_RE.sub("", str(value or ""))).strip()
    if len(re.sub(r"[\W_]+", "", text)) < 2 or _fold(text).startswith("单") or re.match(r"^[^：:]{1,6}[：:]", text):
        return ""
    return "" if _own_company(text) else text


def _labelled(grid: list[list[str]], cells: list, labels, accept=None) -> str:
    """「标签：值」在一格里，或者标签一格、值在右边那一格。没有回空串。`accept`：值收不收（不收接着往下找，交回它整理过的样子）。"""
    # 标签和冒号中间可以夹一截括号（「甲方（定作方）：」「需方（盖章）：」）
    pattern = re.compile(r"^(?:" + "|".join(labels) + r")\s*(?:[（(][^）)：:]{0,10}[）)])?\s*[：:]\s*(.*)$")
    for r, c, t in cells:
        got = pattern.match(t)
        if not got:
            continue
        value = got.group(1).strip()
        if not value:
            row = grid[r]
            value = next((str(x).strip() for x in row[c + 1:c + 4] if str(x).strip()), "")
            if re.match(r"^[^：:]{1,6}[：:]", value):       # 右边那一格是另一个标签：这一格本来就空着
                value = ""
        if value and accept is not None:
            value = accept(value)
        if value:
            return value
    return ""


def _requirements_under(grid: list[list[str]], cells: list) -> str:
    """订货明细那一种：加工要求不带「加工要求：」标题，写在表头「备注」那一栏下面（合并成一大块）。
    取那一栏表头下面的字，到小计 / 合计那一行为止。"""
    head = next(((r, c) for r, c, t in cells if _fold(t) == "备注"), None)
    if head is None:
        return ""
    hr, hc = head
    lines: list[str] = []
    for r in range(hr + 1, len(grid)):
        row = grid[r]
        first = _fold(next((x for x in row if str(x).strip()), ""))
        if first.startswith(("小计", "合计", "注：", "注:")):
            break
        text = str(row[hc]).strip() if hc < len(row) else ""
        if text and _fold(text) not in ("高度(mm)", "宽度w(mm)", "宽度(mm)"):
            lines.append(text)
    return "\n".join(lines)


def _formula_gaps(path: str) -> bool:
    """.xlsx 里有没有公式格没存算好的值（openpyxl 写的公式只有 `<f>` 没有 `<v>`；Excel / WPS 存过的两样都有）。读不出当没有。"""
    import zipfile

    if not str(path).lower().endswith((".xlsx", ".xlsm")):
        return False
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if not (name.startswith("xl/worksheets/") and name.endswith(".xml")):
                    continue
                xml = z.read(name).decode("utf-8", "replace")
                for got in re.finditer(r"<c\b[^>]*>(.*?)</c>", xml, re.S):
                    inner = got.group(1)
                    if "<f" in inner and not re.search(r"<v>[^<]+</v>", inner):
                        return True
    except (OSError, zipfile.BadZipFile, KeyError):
        return False
    return False


def _fill_from_cells(doc: ContractDoc) -> None:
    """员工那份是扫描件、按「照原样排版」抄成 Excel 的（2026-10-16 比对组：组1、组4 的员工合同是扫描件）：
    字都在，只是一格一格按原件的位置摆——加工要求一行一格、「合 计」两个字和数字差一行、需方连着标签写在一格里，
    `parse_contract` 认不出这几样。这里只**补原来没读出的那几样**，读出了的一格不动。"""
    grids = _grids_of(doc.path)
    if not grids:
        return

    def cells_of(g):
        return [(r, c, str(t or "").strip()) for r, row in enumerate(g) for c, t in enumerate(row) if str(t or "").strip()]

    grid = grids[0]
    cells = cells_of(grid)
    every = [(g, cells if g is grid else cells_of(g)) for g in grids]
    # 抬头那几格每一张工作表都找（先找第一张）：合同那张需方空着、明细那张写着「客户名称：」（2026-12-12 比对组组5 烟台国晶）
    for key, labels in _HEAD_LABELS:
        if str(doc.head.get(key) or "").strip():
            continue
        accept = _party if key == "customer" else None
        value = next((v for g, gc in every if (v := _labelled(g, gc, labels, accept))), "")
        if value:
            doc.head[key] = value
    if not doc.requirements:
        # 每一张都找（照原样摆成格子的 PDF 第一张常是封面）
        under = next((u for g, gc in every if (u := _requirements_under(g, gc))), "")
        if under:
            doc.requirements, doc.numbered = _requirements(under)
    if not str(doc.head.get("pickup_method") or "").strip():
        everywhere = [t for _g, gc in every for _r, _c, t in gc]
        ticked = [w for w in ("代办运输", "自提") for t in everywhere
                  if re.search(w + r"\s*[（(]\s*√\s*[）)]", t)]       # 合同模板上打的就是「√」
        # Word 大合同：「√方式1：甲方自提，乙方负责装货」「√方式2乙方负责送货…」（2026-12-12）
        for t in everywhere:
            way = _WAY_TICK_RE.match(t)
            if way:
                ticked.append("自提" if "自提" in way.group(1) else "送货" if "送" in way.group(1) else "")
        ticked = [w for w in ticked if w]
        if len(ticked) == 1:
            doc.head["pickup_method"] = ticked[0]
    if not doc.requirements:
        anchor = next(((r, c, t) for r, c, t in cells if re.match(r"^加工要求\s*[：:]?", t)), None)
        if anchor is not None:
            ar, ac, at = anchor
            lines = [re.sub(r"^加工要求\s*[：:]?\s*", "", at)]
            empty = 0
            for r in range(ar + 1, len(grid)):
                row = grid[r]
                if any(_fold(x).startswith(_STOP_WORDS) for x in row[max(0, ac - 1):]):
                    break
                # 照原样抄出来的那几行常常比标题往右挪一两格（组4：「加工要求:」在 X 列、条目在 Y 列）
                text = next((str(row[c]).strip() for c in range(ac, min(ac + 3, len(row))) if str(row[c]).strip()), "")
                if text:
                    lines.append(text)
                    empty = 0
                else:
                    empty += 1
                    if empty > 6:
                        break
            doc.requirements, doc.numbered = _requirements("\n".join(x for x in lines if x))
    totals = doc.totals
    if totals.get("合计金额") is None or totals.get("合计面积") is None or totals.get("合计数量") is None:
        head_row = next((r for r, row in enumerate(grid)
                         if any(_fold(x).startswith("数量") for x in row) and any("面积" in _fold(x) for x in row)), None)
        mark = next((r for r, row in enumerate(grid)
                     if any(_fold(x) == "合计" for x in row)
                     or ("合" in [_fold(x) for x in row] and "计" in [_fold(x) for x in row])), None)
        if head_row is not None and mark is not None:
            head = grid[head_row]
            cols = {"合计数量": next((c for c, x in enumerate(head) if _fold(x).startswith("数量")), None),
                    "合计面积": next((c for c, x in enumerate(head) if "面积" in _fold(x)), None),
                    "合计金额": next((c for c, x in enumerate(head) if _fold(x).startswith("金额")), None)}
            for r in (mark, mark - 1, mark + 1, mark - 2, mark + 2):
                if not 0 <= r < len(grid):
                    continue
                row = grid[r]
                got = {k: _money(row[c]) for k, c in cols.items() if c is not None and c < len(row) and _fold(row[c])}
                if got.get("合计金额") is not None:
                    for k, v in got.items():
                        if totals.get(k) is None and v is not None:
                            totals[k] = int(v) if k == "合计数量" and float(v).is_integer() else v
                    break
    if totals.get("合计金额") is None:
        # 合计写成一整句（Word 大合同「合计—(人民币)：RMB  227757.32 元，其中增值税…」），只认「合计」后面紧跟着、带「元」的那个数
        # 照原样摆成格子的 PDF 那一句断在几格里（「合计—(人民币)：RMB」|「230945.71 元，其中…」）：一行的字接起来找
        lines = [" ".join(str(x).strip() for x in row if str(x or "").strip()) for g in grids for row in g]
        said = next((m for t in lines if (m := _PROSE_TOTAL_RE.search(t))), None)
        if said is not None:
            totals["合计金额"] = _money(said.group(1))
    for key, word in (("预付定金", "预付定金"), ("应结算货款", "应结算货款")):
        if totals.get(key) is not None:
            continue
        for r, c, t in cells:
            if word not in _fold(t):
                continue
            tail = re.split(r"[：:]", t, maxsplit=1)
            value = _money(tail[1]) if len(tail) > 1 and _fold(tail[1]) else _right_number(grid[r], c)
            if value is not None:
                totals[key] = value
            break


def _settings(cfg: dict | None = None) -> dict:
    from bll.knowledge.config import settings

    return settings(cfg).get("rule_learn") or {}


def _num_differs(a, b, tol: float, *, gaps: bool = False) -> bool:
    """两个数差不差。`gaps`：有一份是公式没存值的（`formula_gaps`），一边空着就不算差（读不出来不等于不一样）。"""
    if a is None and b is None:
        return False
    if a is None or b is None:
        return not gaps
    try:
        return abs(float(a) - float(b)) > tol
    except (TypeError, ValueError):
        return str(a) != str(b)


def _shown(value) -> str:
    if value is None or value == "":
        return "（空着）"
    if isinstance(value, float):
        from bll.numfmt import fmt_num

        return fmt_num(value)
    return str(value)


def _capped(rows: list, cap: int) -> dict | list:
    if cap <= 0 or len(rows) <= cap:
        return rows
    return {"前几条": rows[:cap], "一共": len(rows)}


def _cap_of(conf: dict, cap: int | None) -> int:
    if cap is not None:
        return int(cap)
    try:
        return int(conf.get("list_cap") if conf.get("list_cap") is not None else 30)
    except (TypeError, ValueError):
        return 30


def _tol(conf: dict, key: str, default: float) -> float:
    try:
        value = conf.get(key)
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _pieces(human: ContractDoc, machine: ContractDoc, conf: dict, names: tuple[str, str], cap: int) -> dict:
    a_name, b_name = names
    area_tol = _tol(conf, "area_tol", 0.001)
    money_tol = _tol(conf, "money_tol", 0.1)
    # 编号照同一套记号写法比（2026-12-08 真跑比对组组8）：2026-12-07 起程序写「N-BL-06/粘附框」、员工合同上是「N-BL-06；粘附框」，
    # 记号一样只是隔法不同，不算编号对不上——不然每一单都报十几条，每日合同分析与规则学习会照着提「改回『；』」的规则
    from bll.formats.glass_no_marks import tidy as _tidy_no

    a = [_tidy_no(p.no_head) for p in human.pieces]
    b = [_tidy_no(p.no_head) for p in machine.pieces]
    gaps = human.formula_gaps or machine.formula_gaps
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    same, differs, renamed, only_h, only_m = 0, [], [], [], []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            for hp, mp in zip(human.pieces[i1:i2], machine.pieces[j1:j2]):
                bits = []
                if _fold(hp.no_rest) != _fold(mp.no_rest):
                    bits.append(f"编号下面那一行：{a_name}「{hp.no_rest or '（没有）'}」，{b_name}「{mp.no_rest or '（没有）'}」")
                for label, x, y, tol in (("高", hp.height, mp.height, 0.5), ("宽", hp.width, mp.width, 0.5),
                                         ("数量", hp.qty, mp.qty, 0.0), ("面积", hp.area, mp.area, area_tol),
                                         ("单价", hp.unit_price, mp.unit_price, money_tol),
                                         ("金额", hp.amount, mp.amount, money_tol)):
                    if _num_differs(x, y, tol, gaps=gaps and label in ("面积", "金额")):
                        bits.append(f"{label}：{a_name} {_shown(x)}，{b_name} {_shown(y)}")
                if bits:
                    differs.append({"编号": hp.no_head, "不一样的": bits})
                else:
                    same += 1
            continue
        hs, ms = human.pieces[i1:i2], machine.pieces[j1:j2]
        if op == "replace":
            for hp, mp in zip(hs, ms):
                renamed.append({a_name: hp.glass_no, b_name: mp.glass_no})
            hs, ms = hs[len(ms):], ms[len(hs):]
        only_h += [p.glass_no for p in hs]
        only_m += [p.glass_no for p in ms]
    out: dict = {"对得上的片数": same}
    if differs:
        out["编号对上了、别的格不一样"] = _capped(differs, cap)
    if renamed:
        out["编号对不上（按先后成对摆）"] = _capped(renamed, cap)
    if only_h:
        out[f"只在{a_name}那份"] = _capped(only_h, cap)
    if only_m:
        out[f"只在{b_name}那份"] = _capped(only_m, cap)
    return out


def _requirements_diff(human: ContractDoc, machine: ContractDoc, names: tuple[str, str], cap: int) -> dict:
    a_name, b_name = names
    a = [line_key(x) for x in human.requirements]
    b = [line_key(x) for x in machine.requirements]
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    same, rewritten, only_h, only_m = [], [], [], []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            same += human.requirements[i1:i2]
            continue
        hs, ms = list(human.requirements[i1:i2]), list(machine.requirements[j1:j2])
        if op == "replace":
            # 一对一对认：像的（相似度过半）算「写法不同」，剩下的各归各
            used = set()
            for h in list(hs):
                best, score = None, 0.0
                for k, m in enumerate(ms):
                    if k in used:
                        continue
                    ratio = difflib.SequenceMatcher(a=line_key(h), b=line_key(m), autojunk=False).ratio()
                    if ratio > score:
                        best, score = k, ratio
                if best is not None and score >= 0.5:
                    used.add(best)
                    rewritten.append({a_name: h, b_name: ms[best]})
                    hs.remove(h)
            ms = [m for k, m in enumerate(ms) if k not in used]
        only_h += hs
        only_m += ms
    # 整行挪了位置的（difflib 只认先后一致的那几段）：两边都有的不算多出来、也不算少了
    moved_h = {line_key(x) for x in only_h} & {line_key(x) for x in only_m}
    moved = [x for x in only_h if line_key(x) in moved_h]
    only_h = [x for x in only_h if line_key(x) not in moved_h]
    only_m = [x for x in only_m if line_key(x) not in moved_h]
    out: dict = {"一样的行数": len(same) + len(moved)}
    if rewritten:
        out["写法不同"] = _capped(rewritten, cap)
    if only_h:
        out[f"只在{a_name}那份"] = _capped(only_h, cap)
    if only_m:
        out[f"只在{b_name}那份"] = _capped(only_m, cap)
    if moved:
        out["两边都有、先后不同"] = _capped(moved, cap)
    if human.numbered != machine.numbered:
        out["编号"] = (f"{a_name}那份" + ("编了号" if human.numbered else "没编号") + f"，{b_name}那份"
                     + ("编了号" if machine.numbered else "没编号"))
    return out


def _extras_diff(human: ContractDoc, machine: ContractDoc, names: tuple[str, str], money_tol: float,
                 cap: int) -> dict | str:
    """附加计费行（粘附框按米、打孔按个……）两边比：按名目对，对上的比数量、单价、金额；只在一边有的各摆出来。
    原先不比这几行——试转那份多出几行没价的附加计费、合计因此空着，对照只说「合计金额空着」，模型就猜错了原因（2026-11-02）。"""
    a_name, b_name = names
    left = list(machine.extras)
    differs, only_h = [], []
    for e in human.extras:
        k = next((i for i, m in enumerate(left) if _extra_key(m["name"]) == _extra_key(e["name"])), None)
        if k is None:
            only_h.append(e["name"])
            continue
        m = left.pop(k)
        bits = [f"{label}：{a_name} {_shown(e[key])}，{b_name} {_shown(m[key])}"
                for label, key, tol in (("数量", "qty", 0.001), ("单价", "unit_price", money_tol),
                                        ("金额", "amount", money_tol))
                if _num_differs(e[key], m[key], tol)]
        if bits:
            differs.append({"名目": _extra_key(e["name"]) or e["name"], "不一样的": bits})
    only_m = [m["name"] + ("" if m.get("amount") is not None or m.get("unit_price") is not None else "（没有单价也没有金额）")
              for m in left]
    out: dict = {}
    if differs:
        out["名目对上了、数不一样"] = _capped(differs, cap)
    if only_h:
        out[f"只在{a_name}那份"] = _capped(only_h, cap)
    if only_m:
        out[f"只在{b_name}那份"] = _capped(only_m, cap)
    return out or "没有"


def _program_dated(machine: ContractDoc) -> bool:
    """转出来那一份的订货时间是不是程序照本厂资料填的「开单当天」（`contract_wording.order_date_today`）：
    配了这一项、而且那一份的订货时间正是今天或那份文件写成的那一天（北京时间）。这时它和员工那份不一样，只是两份开在不同的日子，不是规则的事——
    原先照差异报，模型据此劝人「找管理员改本厂资料」（2026-11-02 真模型跑组10）。"""
    try:
        from datetime import datetime

        from bll import clock, dates
        from bll.formats.ai_form import _wording  # noqa: PLC2701 - 本厂话术的读法只此一份

        if _wording().get("order_date_today") is not True:
            return False
        day = dates.parse(machine.head.get("order_date", ""))
        if day is None:
            return False
        made = {dates.parse(clock.today_str())}
        try:                                   # 早先转出来的那一份：开单当天就是它写成那一天
            made.add(datetime.fromtimestamp(Path(machine.path).stat().st_mtime, clock.FACTORY_TZ).date())
        except (OSError, TypeError, ValueError):
            pass
        return day in made
    except Exception:  # noqa: BLE001 - 判不出就照常当差异报
        return False


#: 缺省的两边叫法（`diff` 的 `names`）。回归时「草稿前」「草稿后」两次对照都用它，两次的差异行才比得上
NAMES = ("人工", "明言大脑")


def diff(human: ContractDoc, machine: ContractDoc, cfg: dict | None = None, *,
         names: tuple[str, str] = NAMES, cap: int | None = None) -> dict:
    """两份合同的差异（给模型看的一份 dict，不上屏）。只摆事实，不下结论。

    `names`：两边怎么叫（试转那一份叫「试转」）；`cap`：每一类最多摆几条（缺省照 `rule_learn.list_cap`，0 = 不截）。"""
    conf = _settings(cfg)
    cap = _cap_of(conf, cap)
    money_tol = _tol(conf, "money_tol", 0.1)
    area_tol = _tol(conf, "area_tol", 0.001)
    a_name, b_name = names
    out: dict = {a_name: human.name, b_name: machine.name}
    notes = list(human.notes) + list(machine.notes)
    if not human.ok or not machine.ok:
        out["说明"] = notes or ["有一份没读出来，没法比。"]
        return out
    head, by_program = [], []
    for key, zh in HEAD_FIELDS:
        x, y = human.head.get(key, ""), machine.head.get(key, "")
        if key.endswith("_date") and _same_day(x, y):
            continue
        if _fold(x) != _fold(y):
            row = {"格": zh, a_name: x or "（空着）", b_name: y or "（空着）"}
            if key == "order_date" and _program_dated(machine):
                row["为什么"] = f"本厂资料配了「填开单当天」，{b_name}那份是今天转的；两份开在不同的日子，不是规则的事"
                by_program.append(row)
            else:
                head.append(row)
    out["抬头不一样的"] = head or "没有"
    if by_program:
        out["程序照本厂资料填的（不算差异）"] = by_program
    products = []
    for k in range(max(len(human.products), len(machine.products))):
        x = human.products[k] if k < len(human.products) else ""
        y = machine.products[k] if k < len(machine.products) else ""
        if _fold(x) != _fold(y):
            products.append({"第几种": k + 1, a_name: x or "（没有这一种）", b_name: y or "（没有这一种）"})
    out["产品名称不一样的"] = products or "没有"
    out["逐片"] = _pieces(human, machine, conf, names, cap)
    out["加工要求"] = _requirements_diff(human, machine, names, cap)
    out["附加计费不一样的"] = _extras_diff(human, machine, names, money_tol, cap)
    totals = []
    gaps = human.formula_gaps or machine.formula_gaps
    for label in ("合计数量", "合计面积", "合计金额", "预付定金", "应结算货款"):
        x, y = human.totals.get(label), machine.totals.get(label)
        tol = area_tol if label == "合计面积" else (0.0 if label == "合计数量" else money_tol)
        if _num_differs(x, y, tol, gaps=gaps and label != "预付定金"):
            totals.append({"格": label, a_name: _shown(x), b_name: _shown(y)})
    out["合计与付款不一样的"] = totals or "没有"
    if notes:
        out["说明"] = notes
    return out


def _same_day(x, y) -> bool:
    """两个日期写法不同、是同一天（「2026 年 10月 20日」与「2026-10-20」）。认不出日子的不算。"""
    from bll import dates

    a, b = dates.parse(x), dates.parse(y)
    return a is not None and a == b


def diff_files(human_path: str | Path, machine_path: str | Path, *, human_name: str = "", machine_name: str = "",
               cfg: dict | None = None, names: tuple[str, str] = NAMES, cap: int | None = None) -> dict:
    return diff(read_contract(human_path, human_name), read_contract(machine_path, machine_name), cfg,
                names=names, cap=cap)


def items_of(value) -> list:
    """`_capped` 截过的一类拆回列表（截过的只剩前几条，回归时用 `cap=0` 不截）。"""
    if isinstance(value, dict) and "前几条" in value:
        return list(value.get("前几条") or [])
    return list(value) if isinstance(value, list) else []


def difference_lines(result: dict, names: tuple[str, str] = NAMES) -> list[str]:
    """一份对照结果摊成一行一处差异的话（回归时比「草稿前 / 草稿后」：多出来的是新冒出来的，少了的是修好了的）。

    只认差异本身，不认条数：同一处差异两次都在，那一行一字不差。两次对照的 `names` 要一样。"""
    a_name, b_name = names
    lines: list[str] = []
    for row in items_of(result.get("抬头不一样的")):
        lines.append(f"抬头「{row.get('格')}」：{a_name}「{row.get(a_name)}」，{b_name}「{row.get(b_name)}」")
    for row in items_of(result.get("产品名称不一样的")):
        lines.append(f"产品名称第 {row.get('第几种')} 种：{a_name}「{row.get(a_name)}」，{b_name}「{row.get(b_name)}」")
    pieces = result.get("逐片") or {}
    if isinstance(pieces, dict):
        for row in items_of(pieces.get("编号对上了、别的格不一样")):
            for bit in row.get("不一样的") or []:
                lines.append(f"逐片 {row.get('编号')} 的{bit}")
        for row in items_of(pieces.get("编号对不上（按先后成对摆）")):
            lines.append(f"逐片编号对不上：{a_name}「{row.get(a_name)}」，{b_name}「{row.get(b_name)}」")
        for no in items_of(pieces.get(f"只在{a_name}那份")):
            lines.append(f"逐片只在{a_name}那份：{no}")
        for no in items_of(pieces.get(f"只在{b_name}那份")):
            lines.append(f"逐片只在{b_name}那份：{no}")
    req = result.get("加工要求") or {}
    if isinstance(req, dict):
        for row in items_of(req.get("写法不同")):
            lines.append(f"加工要求写法不同：{a_name}「{row.get(a_name)}」，{b_name}「{row.get(b_name)}」")
        for line in items_of(req.get(f"只在{a_name}那份")):
            lines.append(f"加工要求只在{a_name}那份：{line}")
        for line in items_of(req.get(f"只在{b_name}那份")):
            lines.append(f"加工要求只在{b_name}那份：{line}")
        for line in items_of(req.get("两边都有、先后不同")):
            lines.append(f"加工要求先后不同：{line}")
        if req.get("编号"):
            lines.append(f"加工要求编号：{req.get('编号')}")
    extras = result.get("附加计费不一样的") or {}
    if isinstance(extras, dict):
        for row in items_of(extras.get("名目对上了、数不一样")):
            for bit in row.get("不一样的") or []:
                lines.append(f"附加计费「{row.get('名目')}」的{bit}")
        for name in items_of(extras.get(f"只在{a_name}那份")):
            lines.append(f"附加计费只在{a_name}那份：{name}")
        for name in items_of(extras.get(f"只在{b_name}那份")):
            lines.append(f"附加计费只在{b_name}那份：{name}")
    for row in items_of(result.get("合计与付款不一样的")):
        lines.append(f"{row.get('格')}：{a_name} {row.get(a_name)}，{b_name} {row.get(b_name)}")
    return lines


def line_fold(line: str) -> str:
    """比两次对照的差异行用（全角半角、空白不算不一样）。"""
    return _fold(line)


def nearest_in(line: str, texts: list[str], threshold: float = 0.5) -> tuple[str, float]:
    """在几份原件的字里找跟这一行最像的一句（按行与按句号分号切开比）。回 (那一句, 像几成)；都不到 `threshold` 回 ("", 最高的那个数)。

    给模型判「这一行是原件里写着的，还是员工自己知道的」用：只是证据，不是结论。"""
    key = line_key(line)
    if not key:
        return "", 0.0
    # 「磨边：精磨四边」这种：冒号后面那一截在原件里出现了，也算有依据（原件常写成「…，精磨四边。」）
    value = key.split(":", 1)[1] if ":" in key else ""
    best, score = "", 0.0
    for text in texts or []:
        folded_all = re.sub(r"[;；,，、]", "，", _fold(text))
        if key in folded_all:
            return line.strip(), 1.0
        sentences = re.split(r"[\n。；;]+", str(text or ""))
        pieces = [p for s in sentences for p in re.split(r"[，,、]+", s)]
        for raw in sentences + pieces:
            cand = raw.strip()
            ck = line_key(cand)
            if not ck:
                continue
            ratio = difflib.SequenceMatcher(a=key, b=ck, autojunk=False).ratio()
            if len(value) >= 2 and value in ck:
                ratio = max(ratio, 0.5 + 0.5 * len(value) / len(key))
            if ratio > score:
                best, score = cand, ratio
    if score < threshold:
        return "", round(score, 2)
    return best, round(score, 2)
