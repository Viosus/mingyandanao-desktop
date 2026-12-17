"""加工承揽合同 PDF 解析器（同一份合同打印成 PDF，表体与 XLS 版完全一样）。

为什么要有这个模块（2026-09-07 用户报「合同和料单的功能没有正常的运作」后查明）
------------------------------------------------------------------------
`bll/sources/importer` 原先对 PDF 只有一条路：`doc_kind == "task_sheet" or fmt == "pdf_text"`
→ 全部丢给生产任务单解析器。于是真实的合同 PDF
`26.8.17金昌达合同带料钢均质夹胶.pdf`（文件名里明明写着「合同」）被当成生产任务单，
入库成**一张 0 明细行的空壳任务单**——这比读不出更糟：库里多了一张不存在的任务单，
合同本身一个字段都没进去。

版式（对该文件逐词实测，pdfplumber 取词带坐标）
--------------------------------------------
和 XLS 版是同一张单子，横向分两栏：

    x < 553：表头与表体      编号 | 高度H | 宽度W | 数 量/片 | 面积/㎡ | 单价 元/㎡ | 金 额/元
    x ≥ 553：右栏            「加工要求：」大文本块 + 公司名称/开户行/账号/行号

右栏文字与左边的明细行**在版面上交错**（明细在 top=164，右栏注释在 top=168），
所以不能按整行文本读——一行会读成「7920 3063 5 121.2948 610.00 73989.83 钢化：打客户自带标；」。
故：先按 x 切左右两栏，左栏读表体，右栏整块收进 requirements_text。
分栏位置不写死，取「加工要求」/「提货方式」那个词的 x（都没有就退回页宽的 65%）。

表体判据与 XLS 版共用一套口径，逐片明细行并成配置行的逻辑也共用
（`bll/parsers/piece_table.py::merge_piece_rows`）：
- 明细行 = 左栏一行里恰好 6 个数：高度、宽度、数量、面积、单价、金额；
- 「产品名称：…」行管到下一个同类行；
- 「合  计」行给数量/面积/金额，「预付定金 … 应结算货款」给定金与余款；
- 合同号 / 供方 / 需方 / 订货时间 / 交货时间 / 提货方式在整行文本里按标签取
  （合同号在 x=624，属右侧，但它是**表头字段**不是右栏注释，故按整行读）。
  日期认法只认 `bll/dates.parse`（2026-10-04 第五波 W21：手敲的「2026.8.17」也认，年份只认四位，
  认不出写空串）；订货时间与交货时间印在同一行，订货时间只在「交货时间」之前那一截里找。

坑：同一行的词 top 值会差几个点（「合 计」在 380、它的数字在 384），按 top 聚行必须留
容差（这里 6 点）；四舍五入到固定格会把它们切成两行。

附加计费行（2026-11-24 用户「核对功能……只算了玻璃本身的价格，没有把包装、运输、额外加工费算进去」）：
表体里「木箱 900.00」「运费 1000.00」这种行原先一行都不读（只收末尾六个数的行），合同合计里明明含着它们，
核对就报一条假的「合同金额不自洽」，差的正好是这几行（比对组组2 两份新华强合同实测）。现在 `all_fees=True`
（只有导入、重解析与核对框读文件这么传）时，表头与合计之间、不是六个数的行按表头「数量 / 面积 / 单价 / 金额」
那几列的横坐标分数（`_money_columns`，续页沿用第 1 页的），名目照 `bll/parsers/extra_rows.read_fee_row` 认：
写着金额的进 `extra_rows`、没写金额的进 `unpriced_extras`（不落库）。右栏的加工要求不进（「如需代办运输运费另计」
说的是钱在合计外头）。缺省读法一行不多——规则学习的逐格对照（`contract_diff`）读到的与原先一样。
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

from bll import dates
from bll.parsers.extra_rows import read_fee_row
from bll.parsers.piece_table import PieceRow, merge_piece_rows
from schemas.order import (
    Contract,
    ContractExtraRow,
    ContractPriceRow,
    MaterialLine,
    MaterialList,
    MaterialSheet,
)

_PICKUP_RE = re.compile(r"([一-龥]+)\s*[（(]\s*√\s*[)）]")
_NUM_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
_LINE_TOL = 6.0          # 同一行的词 top 容差（点）
_RIGHT_FALLBACK = 0.65   # 找不到栏标时按页宽比例切栏
#: 表头里认哪几列（附加计费行按横坐标分数用）：高度、宽度两列认出来只为了让落在它们下面的数不被算进数量
_HEAD_COLS = (("height", "高度"), ("width", "宽度"), ("qty", "数量"), ("area", "面积"),
              ("unit_price", "单价"), ("amount", "金额"))
#: 一个数离最近那一列的中心超过这么多点就不算那一列的（附加计费行）
_COL_TOL = 40.0


def _iso_date(text: str) -> str:
    """文中第一个日子 → ISO；抽不出返回空串（不编）。认法只认 `bll/dates.parse` 一份
    （2026-10-04 第五波 W21：原先与 xls 版逐字抄了同一条只认「年月日」的正则，手敲的
    「2026.8.17」整格读成空串）。"""
    return dates.iso(dates.parse(text))


def _after_colon(text: str) -> str:
    return re.split(r"[：:]", text, maxsplit=1)[-1].strip()


def _to_num(text: str) -> float | None:
    """一个词是不是一个数。「¥7,000.00」「￥12,392.07」也认（2026-10-16 比对组：员工合同上的定金、余款带人民币符号，原先读不出）。"""
    t = text.strip().lstrip("¥￥").strip()
    return float(t.replace(",", "")) if _NUM_RE.match(t) else None


def _group_lines(words: list[dict]) -> list[list[dict]]:
    """按 top 聚成行（容差 _LINE_TOL），行内按 x 排序。"""
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(w["top"] - lines[-1][0]["top"]) <= _LINE_TOL:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _text_of(line: list[dict]) -> str:
    return " ".join(w["text"] for w in line)


def _split_x(words: list[dict], page_width: float) -> tuple[float, bool]:
    """右栏起点。返回 (x, 是不是按词定出来的)。

    「加工要求」「提货方式」这两个词只印在第 1 页，**续页一个都没有**，
    于是续页只能退回页宽比例——而那个比例会把表体最右边的「金 额」列
    切进右栏丢掉（造双页夹具时实测踩到：157.1068 与 95835.15 全跑进了
    requirements_text）。所以调用方要把第 1 页定出来的 x 带到续页去用：
    同一份合同的版式不会中途改变（2026-09-14）。
    """
    for w in words:
        if w["text"].startswith(("加工要求", "提货方式")):
            return float(w["x0"]) - 4, True
    return page_width * _RIGHT_FALLBACK, False


def is_contract_pdf(path: str | Path) -> bool:
    """看首页文字判这份 PDF 是不是加工承揽合同（给 importer 分流用，不解析）。

    只认单据自己的抬头，不看文件名——文件名不可靠这件事在 `_sniff_xls` 已经踩过一次。
    """
    try:
        with pdfplumber.open(str(path)) as pdf:
            if not pdf.pages:
                return False
            text = re.sub(r"\s+", "", pdf.pages[0].extract_text() or "")
    except Exception:  # noqa: BLE001 - 读不了就当不是，交给原来的路
        return False
    if "加工承揽合同" in text:
        return True
    return "合同号" in text and "供方" in text and "需方" in text


def is_task_sheet_pdf(path: str | Path) -> bool:
    """首页写着「生产任务单」+ JX 任务单号（厂里 ERP 出的，照版式读）。读不了当不是。判据同判档（`registry.task_sheet_title`）。"""
    from bll.parsers.registry import task_sheet_title

    try:
        with pdfplumber.open(str(path)) as pdf:
            if not pdf.pages:
                return False
            text = re.sub(r"\s+", "", pdf.pages[0].extract_text() or "")
    except Exception:  # noqa: BLE001 - 读不了就当不是
        return False
    return task_sheet_title(text)


#: 照原样摆成格子最多读几页（合同那几页加附着的明细；再长的多半不是一份合同）
LAID_OUT_PAGES = 20


@contextmanager
def laid_out_book(path: str | Path):
    """文字版 PDF 照「照原样排版」那条路摆成一份临时工作簿（`bll/formats/pdf_excel`，`scan_vision` 关着：这一步**零模型**）：
    交 (临时 .xlsx 的路径, "") 或 (None, 读不出的那一句)，出了 with 删掉。有一页是扫描件、页数超过 `LAID_OUT_PAGES` 的不摆
    （读一半当整份是一张少了玻璃的单子）。原在 `contract_diff._read_pdf_laid_out`，2026-12-17 挪来给导入、重解析共用。"""
    import gc
    import shutil
    import sys
    import tempfile

    from bll.formats import pdf_excel
    from bll.formats.pdf_rotate import page_count

    name = Path(str(path)).name
    total = page_count(path)
    if total > LAID_OUT_PAGES:                 # 先数页：长的那种（380 页的任务单）别先摆出 20 页再说不读
        yield None, f"「{name}」有 {total} 页，超过 {LAID_OUT_PAGES} 页，没有读。"
        return
    try:
        params = dict(pdf_excel.load_params())
        params["scan_vision"] = False
        params["max_pages"] = LAID_OUT_PAGES
        pages, total, fail, _stopped = pdf_excel.read_pdf(path, params)
        why = ""
        if fail or not pages:
            why = f"「{name}」{(fail or '一页都没有。').rstrip('。')}。"
        elif int(total or 0) > len(pages):
            why = f"「{name}」有 {total} 页，超过 {LAID_OUT_PAGES} 页，没有读。"
        else:
            # 扫描页（没认、整页贴图），以及认过字的扫描页（`vision` 写着模型名）——这里是零模型那一道，都不收
            scans = [i for i, g in enumerate(pages, start=1)
                     if getattr(g, "picture_why", "") == "scan" or getattr(g, "vision", "")]
            if scans:
                why = f"「{name}」第 {'、'.join(str(i) for i in scans)} 页是扫描件，按字读不出。"
        wb = None if why else pdf_excel.build_workbook(pages, params)[0]
    except Exception as exc:  # noqa: BLE001 - 摆不成就说读不出（细节进日志）
        from bll import errtext

        print(f"[pdf_contract] PDF 照原样摆成格子没成 {name}: {exc!r}", file=sys.stderr, flush=True)
        wb, why = None, f"「{name}」读不出来（{errtext.said(exc)}）。"
    if wb is None:
        yield None, why
        return
    tmp = Path(tempfile.mkdtemp(prefix="erpf_contract_"))
    try:
        out = tmp / f"{Path(str(path)).stem or '合同'}.xlsx"
        wb.save(str(out))
        yield str(out), ""
    finally:
        gc.collect()          # 读法里 xlrd 的工作簿攥着文件句柄，不先收掉 Windows 上临时目录删不掉
        shutil.rmtree(tmp, ignore_errors=True)


def read_other(path: str | Path, *, all_fees: bool = False) -> tuple[Contract | None, MaterialList | None]:
    """认不出自家版式的文字版 PDF（别家的合同模板、Word 大合同打的）：照原样摆格子交 `column_map` 认（认表、认行会问模型，
    只在后台线程里调）。交 (合同 | None, 逐片料单 | None)：读出了价档或供方才算合同（同导入认 Excel 合同的口径，`xls_contract`
    里模型说不是合同的不认供方）。用户 2026-12-17「自家格式照版式读，别家的交模型」。不抛。"""
    from bll.formats import column_map
    from bll.parsers.xls_contract import parse_contract

    try:
        with laid_out_book(path) as (book, _why):
            if book is None:
                return None, None
            contract = parse_contract(book, all_fees=all_fees)
            ml = column_map.read_material(book).ml
    except Exception as exc:  # noqa: BLE001 - 读不出当不是合同（细节进日志）
        import sys

        print(f"[pdf_contract] 别家的 PDF 读不出 {Path(str(path)).name}: {exc!r}", file=sys.stderr, flush=True)
        return None, None
    contract.source_file = str(path)
    if ml is not None:
        ml.source_file = str(path)
    return (contract if (contract.price_rows or contract.supplier) else None), ml


def _parse_page(path: str | Path, *, all_fees: bool = False) -> tuple[Contract, list[PieceRow]]:
    """读一份合同 PDF，返回 (表头与合计已填好的 Contract, 逐片明细)。

    2026-09-14 改成**读完所有页**。在此之前这里写死 `pdf.pages[0]`，多页合同
    第 2 页起的明细**根本没进过系统**——不是定位不到，是数据从来没读出来过。
    单页合同的行为逐字不变（下面的状态在只有一页时与原来完全等价）。

    三个跨页状态（一个都不能少，少一个第 2 页就整页丢）：
    - `in_body`：表头「编号 高度H…」通常只印在第 1 页，续页直接就是明细行。
      不带这个状态的话，续页 `body_top` 恒为 0，`if not body_top: continue`
      会把整页明细静默跳过。
    - `config`：「产品名称：…」的分组能跨页延续，续页的行属于上一页那个配置。
    - `table_done`：「合计」一出现表体就结束了，后面几页不再当明细读。

    `all_fees`：表体里的附加计费行也读（见文件头「附加计费行」），缺省不读。
    """
    contract = Contract(source_file=str(path))
    rows: list[PieceRow] = []
    state = _BodyState()
    with pdfplumber.open(str(path)) as pdf:
        if not pdf.pages:
            return contract, []
        for page_no, page in enumerate(pdf.pages, 1):
            words = page.extract_words()
            if not words:
                continue
            right_x, by_word = _split_x(words, float(page.width))
            if by_word:
                state.right_x = right_x          # 第 1 页定的分栏位置，续页接着用
            elif state.right_x is not None:
                right_x = state.right_x

            # 表头字段**只补空的、不覆盖**：续页若重印抬头，不许把第 1 页读对的值冲掉
            _read_header_fields(_group_lines(words), contract, fill_only=page_no > 1)
            page_rows, notes_top = _read_body(
                [w for w in words if float(w["x0"]) < right_x], contract,
                state=state, page_no=page_no, all_fees=all_fees)
            rows.extend(page_rows)
            _read_requirements(
                [w for w in words if float(w["x0"]) >= right_x], notes_top, contract)
    return contract, rows


def contract_and_rows(path: str | Path) -> tuple[Contract, list[PieceRow]]:
    """(抬头与合计已填好的 Contract, 逐片明细)，逐片不并成配置行（规则学习的逐格对照要一片一片比，`contract_diff`）。"""
    return _parse_page(path)


def parse_contract_pdf(path: str | Path, *, all_fees: bool = False) -> Contract:
    """解析加工承揽合同 PDF 为 Contract。读不出的字段留空，绝不编数。
    `all_fees`：表体里的附加计费行也读（文件头「附加计费行」；只有导入、重解析与核对框读文件这么传）。"""
    contract, rows = _parse_page(path, all_fees=all_fees)
    if all_fees:
        contract.fees_complete = True          # 照新认法读的（`Contract.fees_complete`，记进读数快照）
    for merged in merge_piece_rows(rows):
        contract.price_rows.append(ContractPriceRow(
            product_config=merged.product_config, size_tier="",
            area_m2=merged.area_m2, unit_price=merged.unit_price, amount=merged.amount))
    return contract


def parse_material_list_pdf(path: str | Path) -> MaterialList:
    """把合同 PDF 里的逐片明细当料单读出来（同一份文件的第二重身份）。

    这两单（米兰之窗、金昌达）客户只给了合同一份文件，逐片明细就写在合同表体里。
    合同那条路把它并成配置行进价表，明细本身要是不落库，核对与提料单就没料可用。
    故同一份文件既存合同也存料单，两边都指向同一个 file_id，不重复归档。
    """
    contract, rows = _parse_page(path)
    ml = MaterialList(source_file=str(path), project_name=contract.project_name,
                      has_price=any(r.unit_price is not None for r in rows))
    if not rows:
        return ml
    sheet = MaterialSheet(sheet_name="合同明细", project_name=contract.project_name)
    for row in rows:
        sheet.lines.append(MaterialLine(
            glass_no=row.glass_no, product_config=row.product_config,
            width_mm=row.width_mm, height_mm=row.height_mm, qty=row.qty,
            total_area_m2=row.total_area_m2, unit_price=row.unit_price,
            remark=row.remark))
    qty = [r.qty for r in rows if r.qty is not None]
    sheet.total_qty = sum(qty) if len(qty) == len(rows) else None
    sheet.total_area_m2 = contract.total_area_m2
    if contract.requirements_text:
        sheet.notes.append(contract.requirements_text)
    ml.sheets.append(sheet)
    return ml


def _read_header_fields(lines: list[list[dict]], contract: Contract, *,
                        fill_only: bool = False) -> None:
    """整行文本里按标签取表头字段与条款。合同上印的合同号 2026-10-23 起不读（用户「只用订单号」），
    只拿它把同一行左边的供方 / 需方切出来。

    `fill_only=True`（多页合同的第 2 页起）时**只补空着的字段，不覆盖**——
    续页重印的抬头常常是截断的，覆盖会把第 1 页读对的值冲掉（口径同
    `stores.backfill_order` 的「只补空格」）。
    """
    if fill_only:
        before = contract.model_dump()
    terms: list[str] = []
    in_terms = False
    for line in lines:
        text = _text_of(line)
        compact = re.sub(r"\s+", "", text)

        if compact.startswith("供方") and "单位" not in compact and not contract.supplier:
            contract.supplier = _after_colon(re.split(r"合同号", text)[0])
        elif compact.startswith("需方") and "单位" not in compact and not contract.customer:
            contract.customer = _after_colon(re.split(r"合同号", text)[0])
        if compact.startswith("订货时间"):
            # 订货时间只在「交货时间」之前那一截里找（2026-10-04 第五波 W21）：原先整行找第一个日子，
            # 订货时间那格空着或写坏了时，后面的交货时间就被当成订货时间
            before, _sep, after = text.partition("交货时间")
            contract.order_date = _iso_date(before)
            if _sep:
                contract.delivery_date = _iso_date(after)
        if "提货方式" in compact and not contract.pickup_method:
            m = _PICKUP_RE.search(compact)
            if m:
                contract.pickup_method = m.group(1)

        if compact.startswith("备注") and re.search(r"\d", compact):
            in_terms = True
        elif in_terms and (compact.startswith("供方") or compact.startswith("需方")):
            in_terms = False          # 到落款就停
        if in_terms:
            terms.append(text.replace(" ", ""))
    if terms:
        contract.terms_text = "".join(terms)
    if fill_only:
        _restore_nonempty(contract, before)


@dataclass
class _BodyState:
    """跨页延续的表体状态（见 `_parse_page` 的说明）。"""

    in_body: bool = False       # 表头见过没有（续页不重印表头）
    config: str = ""            # 当前「产品名称：…」分组
    table_done: bool = False    # 「合计」出现过没有
    right_x: float | None = None  # 左右分栏位置（第 1 页按词定出来的，续页沿用）
    #: 表头里那几列的横坐标中心（`_money_columns`）：附加计费行按它分数，续页沿用第 1 页的
    money_x: dict | None = None


def _money_columns(line: list[dict]) -> dict:
    """表头一行里 高度 / 宽度 / 数量 / 面积 / 单价 / 金额 各列的横坐标中心。表头常印成几个词（「数」「量/片」、
    「金」「额/元」），拿去掉空白的整行字认，认到的那几个字落在哪几个词上，这一列就是那几个词合起来的宽度。"""
    chars: list[tuple[str, int]] = []
    for i, w in enumerate(line):
        chars.extend((ch, i) for ch in re.sub(r"\s+", "", str(w["text"])))
    text = "".join(c for c, _i in chars)
    out: dict = {}
    for key, label in _HEAD_COLS:
        k = text.find(label)
        if k < 0:
            continue
        idx = {chars[j][1] for j in range(k, k + len(label))}
        out[key] = (min(float(line[i]["x0"]) for i in idx)
                    + max(float(line[i].get("x1", line[i]["x0"])) for i in idx)) / 2
    return out


def _fee_line(line: list[dict], cols: dict):
    """表体里一行不是六个数的：是不是附加计费（「木箱 900.00」「运费 1000.00」「调弧共计4个 300元/个 1200.00」）。
    数按离得最近的那一列分（离得太远、落在高度宽度下面的不算）；单价那一列下面写成字的（「300元/个」）当单价的字；
    其余的字连起来是名目。回 `read_fee_row` 的 (档, ExtraRow) 或 None。"""
    if not cols or not any(k in cols for k in ("amount", "unit_price")):
        return None
    names: list[str] = []
    price_text = ""
    nums: dict = {}
    for w in line:
        t = str(w["text"])
        cx = (float(w["x0"]) + float(w.get("x1", w["x0"]))) / 2
        key = min(cols, key=lambda k: abs(cols[k] - cx))
        near = abs(cols[key] - cx) <= _COL_TOL
        value = _to_num(t)
        if value is not None:
            if near and key in ("qty", "area", "unit_price", "amount") and key not in nums:
                nums[key] = value
            continue
        if near and key == "unit_price" and ("元" in t or "/" in t):
            price_text += t
        else:
            names.append(t)
    name = "".join(names).strip()
    if not name:
        return None
    return read_fee_row(name, price_text=price_text, amount=nums.get("amount"), qty=nums.get("qty"),
                        area=nums.get("area"), unit_price=nums.get("unit_price"), strict=False)


def _read_body(words: list[dict], contract: Contract, *,
               state: "_BodyState | None" = None,
               page_no: int = 1, all_fees: bool = False) -> tuple[list[PieceRow], float]:
    """读左栏表体。返回 (逐片明细, 表体起始 top)——右栏注释按这个 top 起收。

    `state` 让分组与「表体开始了没有」跨页延续；不传就是单页老行为。
    `all_fees`：不是六个数的行再看是不是附加计费（`_fee_line`），是就记进合同的 `extra_rows` / `unpriced_extras`。
    """
    state = state or _BodyState()
    rows: list[PieceRow] = []
    body_top = 0.0

    for line in _group_lines(words):
        text = _text_of(line)
        compact = re.sub(r"\s+", "", text)

        if compact.startswith("编号") and "高度" in compact:
            body_top = float(line[0]["top"])
            state.in_body = True
            if all_fees:
                cols = _money_columns(line)
                if cols:
                    state.money_x = cols
            continue
        if compact.startswith("产品名称"):
            state.config = _after_colon(compact)
            continue
        if compact.startswith("合计") and not compact.startswith("合计金额"):
            state.table_done = True
            nums = [v for v in (_to_num(w["text"]) for w in line) if v is not None]
            if len(nums) >= 3:
                contract.total_area_m2 = nums[-2]
                contract.total_amount = nums[-1]
            elif len(nums) == 2:
                contract.total_area_m2, contract.total_amount = nums
            continue
        if "定金" in compact or "订金" in compact:
            _read_payment_line(line, contract)
            continue
        # 续页没有表头行，靠 state.in_body 判「已经在表体里了」
        if state.table_done or not (body_top or state.in_body):
            continue

        # 一行明细 = 最后六个数（高 宽 数量 面积 单价 金额），前面有字的是编号（2026-10-16 比对组：原先要求整行
        # 恰好六个数，编号格写了「FX-39」「126101000900010」的行一行都读不出——厂里自己开的合同带编号的全丢）
        nums = [_to_num(w["text"]) for w in line]
        if len(nums) >= 6 and all(v is not None for v in nums[-6:]):
            height, width, qty, area, price, amount = nums[-6:]
            glass_no = " ".join(w["text"] for w in line[:-6]).strip()
            rows.append(PieceRow(
                product_config=state.config, glass_no=glass_no, height_mm=height, width_mm=width,
                qty=int(qty), total_area_m2=area, unit_price=price, amount=amount,
                page_no=page_no))
            continue
        if all_fees:
            fee = _fee_line(line, state.money_x or {})
            if fee is not None:
                bucket, e = fee
                extra = ContractExtraRow(name=e.name, qty=e.qty, unit=e.unit, unit_price=e.unit_price,
                                         amount=e.amount)
                (contract.unpriced_extras if bucket == "unpriced" else contract.extra_rows).append(extra)
    return rows, body_top


def _restore_nonempty(contract: Contract, before: dict) -> None:
    """把 `before` 里非空的标量字段原样放回去（`fill_only` 用）。"""
    for key, old in before.items():
        if isinstance(old, (list, dict)) or not old:
            continue
        setattr(contract, key, old)


def _read_payment_line(line: list[dict], contract: Contract) -> None:
    """「预付定金: 0.00 提(送)货前应结算货款： 93395.15」——标签在左、数字在右。"""
    want_deposit = want_balance = False
    for w in line:
        value = _to_num(w["text"])
        if value is not None:
            if want_deposit and contract.deposit is None:
                contract.deposit = value
            elif want_balance and contract.balance_due is None:
                contract.balance_due = value
            continue
        t = w["text"]
        # 标签和数字粘成一个词（「预付定金:￥7,000.00」，2026-10-16 比对组员工合同）：冒号后面那一截是数就是它
        stuck = _to_num(re.split(r"[：:]", t, maxsplit=1)[1]) if re.search(r"[：:]", t) else None
        if "定金" in t or "订金" in t:
            want_deposit, want_balance = True, False
            if stuck is not None and contract.deposit is None:
                contract.deposit, want_deposit = stuck, False
        elif "结算" in t or "余额" in t or "余款" in t:
            want_deposit, want_balance = False, True
            if stuck is not None and contract.balance_due is None:
                contract.balance_due, want_balance = stuck, False


def _read_requirements(words: list[dict], body_top: float, contract: Contract) -> None:
    """右栏整块收进 requirements_text；其中「项目名称：」单独抽出。

    与 XLS 版口径一致：右栏原本就是一个「加工要求」大文本块（含项目名称、膜系、
    账号信息），整块原样存档，不在这里拆条——拆条是核对那一层的事。
    """
    lines = [_text_of(line).replace(" ", "")
             for line in _group_lines(words) if float(line[0]["top"]) >= body_top]
    if not lines:
        return
    contract.requirements_text = "\n".join(lines)
    m = re.search(r"项目名称[：:]\s*(.+)", contract.requirements_text)
    if m:
        contract.project_name = m.group(1).strip()
