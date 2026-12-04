"""导出 Excel 时可选的「厂里单据版式」：把真实模板的表头交给 qwen，让它照这张表整理。

2026-09-16 用户：「此选择框下面再加一个框，用来选择导出 excel 的格式，
目前我们有合同和订单的格式，可以选择性的喂给 ai。」

为什么**列名从模板现读、不写进 YAML**：厂里三种单据的表头本来就不一样，而且不是「差不多」——
    加工承揽合同  编号 | 高度H（mm） | 宽度W（mm） | 数量/片 | 面积/㎡  | 单价元/㎡   | 金额/元
    订单          序号 | 编号 | 高度（mm） | 宽度（mm） | 数量（块） | 平方米 | 单价（元/㎡） | 金额（元） | 备注
    订货明细      序号 | 编号 | 高度(mm) | 宽度W(mm)  | 数量(片)  | 面积(㎡) | 单价(元/㎡)  | 金额(元)  | 备注
（明细那张的宽度列真就多一个「W」，全角半角括号三张各不相同——这些都是原版里的样子，照抄不改。）
在配置里另抄一份，迟早与 `templates/` 那几份走样；而走样的表头喂给模型，出来的 Excel
就和厂里真开出去的单据对不上。所以：**版式清单**在 `config/formats.yaml`（铁律 4，可以加减），
**列名**一律现读原版模板，读不出就如实说、退回「不指定」——不猜一套表头（铁律 3）。

列位判据与写那边、读那边**同一套**（`bll/exports_piece_sheet._COL_RULES` / `locate`）：
按表头文字认角色，绝不写死列号。订单与明细是两行表头（「规格」压着「高度/宽度」），
`locate` 已经处理过，这里直接用它给的 role→列号。

最右那一栏（合同叫「加工要求」、订单与明细叫「备注」）**只在它是个干干净净的短标签时才当一列**：
合同那一格里装的是「提货方式：代办运输（{{…}}）自提（{{…}}）」，是整块合并区不是逐行的列，
当成列喂给模型，模型就会逐行去填提货方式——那是编数。

读表头的结果按「模板文件 + 改动时间 + 大小」缓存在本模块（2026-10-04，`_LAYOUT_CACHE`）：
整理页不再在启动时把 6 份模板都打开一遍，而是第一次要摆下拉时才读；模板改了下一次自然重读。

零 Qt、不联网、不落库。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 角色 → 兜底列名。**只在模板那一格是空的时候用**（两行表头的上半行可能没字）。
#: 不是「标准列名」，别拿它当真值源——真值是模板里那一格的原文。
_ROLE_FALLBACK = {
    "seq": "序号",
    "glass_no": "编号",
    "height": "高度",
    "width": "宽度",
    "qty": "数量",
    "area": "面积",
    "unit_price": "单价",
    "amount": "金额",
}

#: 最右那栏被当成一列的条件：短、且不含占位符（`{{…}}` 说明那是整块文书不是列）
_BLOCK_LABEL_MAX = 8


@dataclass
class ExcelLayout:
    """一种可选的导出版式。`ok=False` 时 `why` 是中文原因，界面照实说。

    `roles` 与 `columns` 一一对应（seq / glass_no / height / width / qty / area /
    unit_price / amount / remark），是**把已经核对过的料单表直接摆进这套版式**用的
    ——那条路一个模型都不叫（铁律 1），也不会出现「同一份文件问两遍得到两个答案」。
    """

    key: str = ""
    title: str = ""
    template: str = ""
    columns: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    #: 这张表的金额列右边有没有「加工要求 / 备注」栏（对账单没有）
    block: bool = True
    ok: bool = False
    why: str = ""
    #: 出什么文件：模板是 xlsx 的出 Excel、是 docx 的出 Word（2026-11-01 大合同）。整份文书只在这一种目标下面摆
    fmt: str = "xlsx"


#: 代码层缺省的版式清单。**别指望 YAML 里有这一段**（2026-09-16 对抗式复核查出，
#: 与 CLAUDE.md 记的 `material-dup` 缺省严重度是同一个坑的第二次）：
#: 厂里机器上的 `config/formats.yaml` 是**装机那天**铺出来的，之后覆盖安装一律原样保留，
#: 而 `bll/config` 是「命中第一份就整份返回、不与模板合并」——新版里新增的段，
#: 在装过 0.6.12 的机器上一行都读不到，于是「导出 Excel 的格式」那个框整个消失、
#: 合同版式那条路点不到，**而且一句话都不说**。仓库里没有真配置，测试永远回落到新模板，
#: 所以这件事只在升级态发生、全套测试都是绿的。
#:
#: `block: false` = **这种单据本来就没有「加工要求 / 备注」那一栏**（对账单的金额就是
#: 最后一列）。缺省 true：那道「金额右边必须有栏位」的护栏对合同 / 订单 / 明细是有用的
#: ——它们真要有地方放加工要求，栏没了要当场说，不能默默印一份没有加工要求的合同。
_BUILTIN_LAYOUTS = (
    {"key": "order", "title": "订单", "template": "订单.xlsx"},
    # 合同摆两条（2026-09-20 用户：「当填写合同的时候，需要有两个选项，一个是带明细一个
    # 是不带。不带就等于所有信息写第一页上」）。**同一份模板**，差别只在附不附第二张明细表。
    {"key": "contract", "title": "加工承揽合同（附明细表）",
     "template": "加工承揽合同.xlsx"},
    {"key": "contract_flat", "title": "加工承揽合同（不附，全写在第一页）",
     "template": "加工承揽合同.xlsx"},
    {"key": "detail", "title": "订货明细", "template": "明细.xlsx"},
    {"key": "statement", "title": "对账单（带序号）", "template": "对账单.xlsx",
     "block": False},
    {"key": "statement_plain", "title": "对账单（不带序号）",
     "template": "对账单（不带序号）.xlsx", "block": False},
    # 大合同（2026-11-01 用户：锦绣前程的大合同格式要能在转格式里转）：模板是 Word，只在「转 Word」下面摆；
    # 产品表最右那一栏「备注」整列合并、写加工要求，不当一列（`block: false`），渲染在 `bll/exports_big_contract.py`
    {"key": "big_contract", "title": "工程玻璃定作加工合同（大合同）", "template": "大合同.docx",
     "block": False},
)


def _declared() -> list[dict]:
    """版式清单。配置里写了就按配置（铁律 4），**没这一段就用代码层缺省**。

    **新版新增的版式要补进去**（2026-09-17 加对账单时踩到的第三次）：厂里机器上的
    `config/formats.yaml` 是装机那天铺出来的，之后覆盖安装一律原样保留，而
    `bll/config` 是「命中第一份就整份返回、不与模板合并」。于是装过 0.6.12 的机器上
    那一段**已经存在**（老三种），照「有就整份按配置」写下去，新加的对账单在那些机器上
    一条都不会出现，**而且一句话都不说**——和缺省严重度、`model.thinking` 是同一个坑。
    所以：配置里写了的按配置（顺序、名字都听它的），**配置里没提到的内置版式补在后面**。
    代价是没法靠删配置来藏掉某一种版式；少一种能选的比「新单据静默消失」轻得多。
    """
    from bll.config import load_formats_config

    rows = (load_formats_config() or {}).get("excel_layouts")
    if not rows:
        rows = [dict(row) for row in _BUILTIN_LAYOUTS]
    else:
        said = {str(r.get("key") or "").strip() for r in rows if isinstance(r, dict)}
        rows = list(rows) + [dict(b) for b in _BUILTIN_LAYOUTS if b["key"] not in said]
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "").strip()
        template = str(row.get("template") or "").strip()
        if not key or not template:
            continue
        out.append({"key": key, "title": str(row.get("title") or key).strip(),
                    "template": template,
                    # 配置里没写就按「有备注栏」——升级上来的机器读到的是老那一段，
                    # 而老那三种确实都有（同 `_BUILTIN_LAYOUTS` 上面那条注释）
                    "block": bool(row.get("block", True))})
    return _with_company(out)


def _with_company(rows: list[dict]) -> list[dict]:
    """盖上这家公司的出单格式（2026-12-03，`company_templates`）：换过的原有格式换名字、记下「公司那一份」，停用的拿掉，
    本厂新建的接在后面。模板路径这里**不去文件桶取**（界面线程上也调）：本机有就写本机那一份，没有留给 `load_layout` 取。"""
    try:
        from bll.formats import company_templates as ct

        recs = ct.active()
    except Exception:  # noqa: BLE001 - 读不到就照随程序发的
        return rows
    if not recs:
        return rows
    out = []
    for row in rows:
        rec = recs.get(row["key"])
        if rec is not None and rec.hidden:
            continue
        if rec is not None and rec.replaced:
            row = {**row, "title": rec.title, "company": rec.key, "block": True}
        out.append(row)
    for rec in ct.new_formats():
        out.append({"key": rec.key, "title": rec.title, "template": "", "company": rec.key, "block": True})
    return out



def layout_titles() -> dict[str, str]:
    """{版式键: 名字}（听配置的，同整理页「导出 Excel 的格式」那一排；只读配置、不开模板）。
    资源页的合同预览（`bll/inbox/doc_preview.py`，2026-11-04）摆版式下拉用。"""
    return {row["key"]: row["title"] for row in _declared()}


def _header_text(ws, rows: range, col: int, role: str) -> str:
    """一列的表头文字：在表头那几行里**取最靠下的那一格非空文字**。

    两行表头的下半行才是真正的列名（订单第 3 行写「规格」、第 4 行才是「高度（mm）/宽度（mm）」），
    取最靠下的那一格正好拿到「高度（mm）」而不是「规格」。
    """
    from bll.exports_piece_sheet import squash

    text = ""
    for r in rows:
        got = squash(ws.cell(row=r, column=col).value)
        if got:
            text = got
    return text or _ROLE_FALLBACK.get(role, role)


def _columns_of(ws, what: str, *, block: bool = True) -> tuple[list[str], list[str]]:
    """返回 (列名, 列角色)，两者一一对应。"""
    from bll.exports_piece_sheet import locate

    layout = locate(ws, what=what, block=block)
    head_rows = range(max(1, layout.group_row - 3), layout.group_row)
    by_col = {col: role for role, col in layout.cols.items()}
    order = sorted(by_col)
    cols = [_header_text(ws, head_rows, col, by_col[col]) for col in order]
    roles = [by_col[col] for col in order]

    block_col = getattr(layout, "block_col", 0)
    # **`block_col` 落在表外 = 这张表根本没有那一栏**（对账单的金额就是最后一列，
    # 那时 `locate` 把它记成 ncols + 1）。只判真假的话会去读一个不存在的格子，
    # 读出空串再退回 `_ROLE_FALLBACK`，凭空多出一列叫「remark」的英文列喂给模型
    # ——模型就会真的去给对账单逐行填备注（2026-09-17 实跑看到的）。
    if 0 < block_col <= layout.ncols:
        label = _header_text(ws, head_rows, block_col, "remark")
        # 干净的短标签才算一列；合同那格是整块文书（带 {{占位符}}），不算
        if label and "{{" not in label and len(label) <= _BLOCK_LABEL_MAX:
            cols.append(label)
            roles.append("remark")
    return cols, roles


#: 读过的模板表头（2026-10-04 卡顿排查 F8-2）：(版式 key, 模板路径) →
#: ((配置那一行, 模板改动时间, 模板大小), 读出来的结果)。
#: 原先缓存挂在整理页的实例上、一次读够到退出（「换了模板重启应用即可」），而且整理页一建出来
#: 就把 6 份模板全用 openpyxl 打开一遍——每次启动多 0.25 秒 CPU、27MB 内存、近 300 个模块，
#: 那个下拉多半一次都不会打开。现在挪到这里、按**模板文件的改动时间与大小**认：模板改了下一次
#: 自然重读（铁律 4「改完即生效」），AI 工具（`bll/ai/file_tools`）与整理页共用这一份。
#: 一个键只留最新一份，不会越攒越多；工作线程与界面线程都会来读，字典单步读写在 GIL 下是安全的，
#: 最坏是两边各读一遍同一份模板，结果一样。
_LAYOUT_CACHE: dict = {}


def _template_stamp(path) -> tuple | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _copy(layout: ExcelLayout) -> ExcelLayout:
    """缓存里那一份不交出去：调用方拿到的是副本，改了也不会改到下一个人。"""
    return ExcelLayout(key=layout.key, title=layout.title, template=layout.template,
                       columns=list(layout.columns), roles=list(layout.roles),
                       block=layout.block, ok=layout.ok, why=layout.why, fmt=layout.fmt)


def _is_docx(template) -> bool:
    return str(template or "").lower().endswith(".docx")


def doc_format(key: str) -> str:
    """这一种版式出什么文件：模板是 Word 的回 "docx"，别的回 "xlsx"。照版式清单里登记的模板名判，不开模板。
    整份文书只在这一种目标下面摆、只走这一种目标的填表那条路（`planner.options_for` / `is_doc_plan`）。"""
    row = next((d for d in _declared() if d["key"] == key), None)
    return "docx" if row is not None and _is_docx(row["template"]) else "xlsx"


def _missing_why(key: str) -> str:
    try:
        from bll.formats import company_templates as ct

        if key in ct.hidden_keys():
            return f"「{ct.display_name(key)}」已经停用。"
    except Exception:  # noqa: BLE001
        pass
    return f"配置里没有「{key}」这种版式（config/formats.yaml 的 excel_layouts）。"


def load_layout(key: str, *, fetch: bool = True) -> ExcelLayout:
    """按 key 取一种版式（含列名）。取不到时 `ok=False`、`why` 说人话。

    读模板表头按「模板文件 + 改动时间 + 大小」缓存（`_LAYOUT_CACHE`），模板一改下一次就重读。
    这家公司换过 / 新建的格式读公司那一份模板（2026-12-03）；`fetch=False`：本机没有那一份时不去文件桶取（界面线程上列选项）。
    """
    row = next((d for d in _declared() if d["key"] == key), None)
    if row is None:
        return ExcelLayout(key=key, ok=False, why=_missing_why(key))
    if row.get("company"):
        # 这家公司自己的模板（2026-12-03）：取不到就停下说原因，绝不退回随程序发的那一份
        from bll.formats import company_templates as ct

        got = ct.resolve(key, fetch_missing=fetch)
        if got.path is None and got.said:
            return ExcelLayout(key=key, title=row["title"], ok=False, why=got.said)
        if got.path is None:
            # 本机还没有、这一次又不许去取（界面线程上列选项）：照能选摆着，转换那一刻在后台取
            return ExcelLayout(key=key, title=row["title"], ok=True, block=True)
        row = {**row, "template": str(got.path)}
    out = ExcelLayout(key=row["key"], title=row["title"], template=row["template"],
                      block=bool(row.get("block", True)),
                      fmt="docx" if _is_docx(row["template"]) else "xlsx")
    from bll.exports_contract import find_template

    path = find_template(row["template"])
    if path is None:
        out.why = f"找不到版式模板「{row['template']}」。这一次按「不指定」整理。"
        return out
    stamp = _template_stamp(path)
    slot = (row["key"], str(path))
    want = (row["title"], row["template"], out.block, stamp)
    hit = _LAYOUT_CACHE.get(slot)
    if stamp is not None and hit is not None and hit[0] == want:
        return _copy(hit[1])
    got = _read_company_layout(out, path) if row.get("company") else _read_layout(out, row, path)
    if stamp is not None:
        _LAYOUT_CACHE[slot] = (want, _copy(got))
    return got


def _read_company_layout(out: ExcelLayout, path) -> ExcelLayout:
    """公司的模板（标记过、带占位）：表体那几列从占位读回来（`template_mark.read_marked`），不照随程序发的那几份认表头。
    表体一列都没有也照样能选（填表那一条看的是模板上的空格，`template_blanks`）。"""
    try:
        from openpyxl import load_workbook

        from bll.formats import doc_fields as df
        from bll.formats import template_mark

        wb = load_workbook(str(path))
        try:
            table = template_mark.read_marked(wb).table
        finally:
            wb.close()
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[excel_layouts] 读不了公司模板 {path}: {exc!r}", file=sys.stderr, flush=True)
        out.why = f"本厂的「{out.title}」格式文件读不出来（文件可能坏了）。"
        return out
    if table is not None:
        for col in sorted(table.columns):
            role = table.columns[col]
            out.columns.append(df.name_of(df.ROW + role))
            out.roles.append(role)
    out.ok = True
    return out


def _read_layout(out: ExcelLayout, row: dict, path) -> ExcelLayout:
    """真去打开模板读表头（openpyxl；Word 模板读第一张表的表头）。只由 `load_layout` 在缓存没中时调。"""
    try:
        if _is_docx(path):
            out.columns, out.roles = _docx_columns(path)
        else:
            from openpyxl import load_workbook

            wb = load_workbook(str(path))
            try:
                out.columns, out.roles = _columns_of(wb.active, row["title"], block=out.block)
            finally:
                wb.close()
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[excel_layouts] 读不了模板 {path}: {exc!r}", file=sys.stderr, flush=True)
        out.why = (f"版式模板「{row['template']}」读不出表头（文件可能被改过或损坏）。"
                   "这一次按「不指定」整理。")
        return out
    if not out.columns:
        out.why = f"版式模板「{row['template']}」里没认出表体的列。这一次按「不指定」整理。"
        return out
    out.ok = True
    return out


#: Word 模板产品表表头 → 角色（只拿来说明有哪几列；Word 的整份文书走填表那条路，不走摆表）
_DOCX_ROLE_WORDS = (("序号", "seq"), ("配置", "config"), ("尺寸", "size"), ("单价", "unit_price"),
                    ("总价", "amount"), ("金额", "amount"), ("块", "qty"), ("M2", "area"), ("面积", "area"),
                    ("备注", "remark"))


def _docx_texts(doc):
    """Word 文档里每一段的文字，**按文档里的先后**（正文段落与表格交错，表格逐格、同一格的段落并成一行）。
    纵向合并的续格（python-docx 会把它指回起始格）只算一次。"""
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            yield Paragraph(el, doc).text
        elif el.tag == qn("w:tbl"):
            table = Table(el, doc)
            for tr in table._tbl.tr_lst:  # noqa: SLF001
                for tc in tr.tc_lst:
                    yield "\n".join(Paragraph(p, doc).text for p in tc.findall(qn("w:p")))


def _docx_header(doc) -> list[str]:
    from bll.exports_piece_sheet import squash

    if not doc.tables:
        return []
    head = doc.tables[0]._tbl.tr_lst[0]  # noqa: SLF001
    from docx.oxml.ns import qn

    return [squash("".join(t.text or "" for t in tc.iter(qn("w:t")))) for tc in head.tc_lst]


def _docx_columns(path) -> tuple[list[str], list[str]]:
    """Word 模板第一张表（产品表）的表头 → (列名, 角色)。「备注」那一列整列合并写加工要求，不算一列。"""
    from docx import Document

    cols: list[str] = []
    roles: list[str] = []
    for name in _docx_header(Document(str(path))):
        role = next((r for word, r in _DOCX_ROLE_WORDS if word in name.upper().replace("Ｍ", "M")), "")
        if not name or role == "remark":
            continue
        cols.append(name)
        roles.append(role or name)
    return cols, roles


def available() -> list[ExcelLayout]:
    """界面上可选的全部版式（含读不出来的那些——如实摆出来并写明为什么）。

    模板没改过时走 `load_layout` 的缓存：只剩读配置（`bll/config` 自己也按改动时间缓存）
    与每份模板一次 stat，界面每刷新一次调一遍也不卡。"""
    return [load_layout(d["key"], fetch=False) for d in _declared()]


# ---------------------------------------------------------------- 把空白原版喂给模型

#: 模板里那两个打勾的格子由**模块**决定，不问模型（2026-09-08 口径：
#: 合同上印错运输责任比空着严重得多，认不出两个框都留空）。
#: 它们对应的语义问题是「提货方式」，在 `_ASK_EXTRA` 里问。
#: `summary` 是对账单结语那一句（「共计 X 元。已付定金 Y 元，还需支付货款 Z 元。」）
#: ——**那句话里全是钱，一个字都不能问模型**（铁律 2），由 `exports_statement_xls` 拼。
#: `contract_no` 是合同上「合同号」那一格：2026-10-23 起印这一单的订单号（用户「只用订单号」，纸面合同上的合同号
#: 彻底不读），程序填（`ai_form.fill_doc_form(order_no=)`），不问模型、不进缺漏确认窗。
#: 大合同（2026-11-01，`bll/exports_big_contract.py`）上程序填的那几格：两处勾（包装、提货方式）与「方式几」、合计 / 增值税 /
#: 不含税金额 / 大写（钱由程序算，铁律 2）、签订日期（开单当天，同加工承揽合同）、定金（万元那一格，取原件的定金或本厂缺省）
_BIG_CONTRACT_FILLS = ("pack_iron", "pack_box", "mode_no", "total_amount", "vat_amount", "net_amount",
                       "amount_upper", "sign_yy", "sign_month", "sign_day", "sign_date", "deposit_wan")
_MODULE_FILLS = ("pickup_ship", "pickup_self", "summary", "contract_no") + _BIG_CONTRACT_FILLS

#: 给模型看的空白原版上，程序填的那几格写成什么（不写成「＿＿」——那是「要你填的空」）
_PROGRAM_SLOTS = {"contract_no": "（订单号，程序填）"}
#: Word 模板（大合同）的空白原版上另外几格程序填的写成什么。只给 Word 模板用：Excel 合同上那两个勾一直印成「＿＿」，
#: 改了就改了那几种单据的提示词
_DOCX_PROGRAM_SLOTS = {**{k: "（程序填）" for k in _BIG_CONTRACT_FILLS},
                       "pickup_ship": "（勾，程序填）", "pickup_self": "（勾，程序填）",
                       "pack_iron": "（勾，程序填）", "pack_box": "（勾，程序填）", "mode_no": ""}
#: Word 模板上空格的名字（缺漏确认窗里那一行就叫这个，铁律 12：只摆名字）。没列到的 key 取那一格前面那几个字
_DOCX_BLANK_NAMES = {
    "customer": "定作方",
    "site_address": "工地地址",
    "project_name": "项目名称",
    "delivery_address": "送货地点",
    "receiver": "接货人与电话",
    "lead_days": "生产工期（天）",
    "deposit_days": "定金几天内付",
    "payment_terms": "付款方式",
    "order_signer": "订单签字人",
    "acceptor": "验收人员",
    "customer_rep": "甲方代表人",
    "customer_address": "甲方地址",
    "customer_bank": "甲方开户银行",
    "customer_bank_account": "甲方账号",
    "customer_tel": "甲方电话",
}

#: 模板上没有空格、但渲染那边要用的几项（问法与模板上的空格并列交给模型）
_ASK_EXTRA = {
    "delivery_mode": "提货方式，只回「代办运输」或「自提」两者之一；原文两个框都没打勾就填 null",
    "supplier": "供方公司全称",
    "project_name": "项目名称",
    "customer_tax_no": "需方税号",
}

#: 占位符 key → 问模型时补一句怎么填（模板上的标签已经说明了「这一格是什么」，
#: 这里只补「要填成什么样子」）。没列到的 key 按标签原样问。
_BLANK_HINT = {
    "customer": "公司全称，照原文抄",
    "order_date": "订货日期，照原文抄",
    "delivery_date": "交货日期本身，只要日期；后面括号里的固定说明是表上印好的，不要抄进来",
    "requirements": "整段加工要求原文，一行一条、换行分隔；**这一项最容易漏**，"
                    "它通常在表格右边那一整栏里或者表格下方，抄全、一条不许少",
    # 大合同（2026-11-01）上那几格
    "site_address": "工程 / 项目所在的地址（工地地址），只写地址；营业执照、资质证书上写的是甲方单位自己的地址，不是工地；"
                    "单独发来的一张地图定位（一个单位名 + 地址的截图）多半就是工地；原文没写填 null",
    "delivery_address": "乙方送货送到哪儿（收货单位与地址），照原文抄；单独发来的地图定位（单位名 + 地址）多半就是送货地点，"
                        "营业执照、资质证书上甲方自己的地址不是；原文没说送到哪儿填 null",
    "project_name": "原文写明的工程 / 项目名称；没写明就填 null，别拿地图定位上的单位名或甲方公司名顶",
    "receiver": "收货那一边的接货人与联系电话（如「张总 13900000000」），照原文抄；原文没写填 null",
    "lead_days": "生产工期，只填天数（一个数）；原文没写填 null",
    "deposit_days": "合同签订后几天内付定金，只填天数（一个数）；原文没写填 null",
    "payment_terms": "付款方式（如「发货前付清全款」），照原文抄；原文没写填 null",
    "order_signer": "甲方指定在书面订单上签字的人（一两个人名），原文没写填 null",
    "acceptor": "甲方指定的验收人员（姓名，有电话带上电话），原文没写填 null",
}


@dataclass
class Blank:
    """空白原版上的一个空格：`key` 是模板里的占位符名，`label` 是它在表上的那句话（Word 模板是这一格的名字），
    `context` 是问模型时摆的那一截原文（Word 模板一段话很长、一段里有几个空，只摆这一格前后那几个字；Excel 模板与 `label` 相同）。"""

    key: str = ""
    label: str = ""
    cell: str = ""
    context: str = ""

    @property
    def ask(self) -> str:
        hint = _BLANK_HINT.get(self.key, "")
        shown = self.context or self.label
        said = f"表上写着「{shown}」" if shown else "表上这一格没有标签"
        return f"{said}；{hint}" if hint else said


def _clean_label(text: str, key: str) -> str:
    """一格的原文 → 给模型看的标签。把占位符抹掉、只留人看得懂的那句话。

    本厂那几格（`{{company_*}}`）写成「（本厂）」：那是程序按本厂资料填的，不要模型抄，
    也用不着把本厂的开户行账号发给模型（2026-09-28，见 bll/company.py）。"""
    import re

    from bll import company

    said = company.picture_text(str(text or ""))
    for slot, shown in _PROGRAM_SLOTS.items():
        said = said.replace("{{" + slot + "}}", shown)
    # 公司模板（2026-12-03）还有带点的占位（`{{row.width}}`、`{{total.amount}}`）：一样写成空格；随程序发的那几份没有
    said = re.sub(r"\{\{[a-zA-Z0-9_.]+\}\}", "＿＿", said)
    said = " ".join(said.split())
    return said[:60]


def template_blanks(layout: ExcelLayout) -> list[Blank]:
    """**把空白原版上的每一个空格读出来**（2026-09-16 用户：「没有把 samples 里的合同.xls
    喂给 ai，让它用提取到的信息去填这个模板」）。

    在此之前问模型的是**我们自己写死的一份字段清单**——模板长什么样、上面有几个空、
    每个空的标签是什么，模型从头到尾没见过。两个后果：模板改一格（加一项、改个叫法），
    问法不会跟着改，那一格从此静默空着；而模型也不知道自己填的东西要落到哪儿。
    现在逐格扫 `{{key}}`，把 key 与它在表上的那句话一起交出去。

    同一个 key 在表上出现两次（「需方：」与落款「需方 单位：」都是 customer）只问一次。
    `_MODULE_FILLS` 那两个打勾的格子不问模型（铁律 1：打勾由模块按提货方式定）。
    本厂那几格（`{{company_*}}`）也不问：由程序按本厂资料填（`bll/company.py`）。
    """
    import re

    from bll import company
    from bll.exports_contract import find_template

    path = find_template(layout.template) if layout.template else None
    if path is None:
        return []
    if _is_docx(path):
        return _docx_blanks(path)
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(path))
    except Exception as exc:  # noqa: BLE001 - 细节进日志，调用方退回老问法
        import sys

        print(f"[excel_layouts] 读不了模板空格 {path}: {exc!r}", file=sys.stderr, flush=True)
        return []
    out: list[Blank] = []
    seen: set[str] = set()
    try:
        for row in wb.active.iter_rows():
            for cell in row:
                text = str(cell.value or "")
                for key in re.findall(r"\{\{([a-zA-Z0-9_]+)\}\}", text):
                    if key in seen or key in _MODULE_FILLS or company.is_company_key(key):
                        continue
                    seen.add(key)
                    out.append(Blank(key=key, label=_clean_label(text, key),
                                     cell=cell.coordinate))
    finally:
        wb.close()
    return out


def template_has(layout: ExcelLayout, key: str) -> bool:
    """这份模板上到底有没有 `{{key}}` 这一格。

    用来**按单据本身决定要不要问 / 要不要报缺**，而不是按 key 硬分支：对账单上没有
    提货方式那两个打勾的格子，照合同那样无条件报一句「两个框都空着——签之前手工勾一个」
    就是对着一份根本没有那两个框的单据说瞎话（铁律 6）。
    """
    from bll.exports_contract import find_template

    path = find_template(layout.template) if layout and layout.template else None
    if path is None:
        return False
    needle = "{{" + key + "}}"
    if _is_docx(path):
        try:
            from docx import Document

            return any(needle in text for text in _docx_texts(Document(str(path))))
        except Exception:  # noqa: BLE001 - 读不了就当没有，调用方少说一句话而已
            return False
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(path))
    except Exception:      # noqa: BLE001 - 读不了就当没有，调用方少说一句话而已
        return False
    try:
        for row in wb.active.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and needle in cell.value:
                    return True
    finally:
        wb.close()
    return False


def template_picture(layout: ExcelLayout, *, max_rows: int = 40) -> str:
    """空白原版的**版面**，摆成一段文字交给模型：每行一句，空格写成「＿＿」。

    光给一串 key 不够——模型要知道这张表长什么样（抬头、表体那几列、合计行、
    付款方式行、落款），才知道自己抄回来的东西该是什么粒度。
    """
    from bll.exports_contract import find_template

    path = find_template(layout.template) if layout.template else None
    if path is None:
        return ""
    if _is_docx(path):
        return _docx_picture(path)
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(path))
    except Exception:  # noqa: BLE001 - 给不出版面就退回只给空格清单
        return ""
    lines: list[str] = []
    try:
        for row in wb.active.iter_rows(max_row=max_rows):
            cells = [_clean_label(c.value, "") for c in row if str(c.value or "").strip()]
            if cells:
                lines.append(" | ".join(cells))
    finally:
        wb.close()
    return "\n".join(lines)


# ---------------------------------------------------------------- Word 模板（大合同，2026-11-01）

def _docx_clean(text: str, keep: str = "") -> str:
    """Word 模板里一段话 → 给模型看的样子：本厂那几格写「（本厂）」、程序填的写成说明，要填的空写「＿＿」。
    `keep` 给了就只把这一格写成「＿＿」，同一段里别的空去掉（一段话里有几个空时，问哪一格就只摆哪一格）。"""
    import re

    from bll import company

    said = company.picture_text(str(text or ""))
    for slot, shown in {**_PROGRAM_SLOTS, **_DOCX_PROGRAM_SLOTS}.items():
        said = said.replace("{{" + slot + "}}", shown)
    if keep:
        said = said.replace("{{" + keep + "}}", "＿＿")
        said = re.sub(r"\{\{[a-zA-Z0-9_]+\}\}", "", said)
    else:
        said = re.sub(r"\{\{[a-zA-Z0-9_]+\}\}", "＿＿", said)
    return " ".join(said.split())


def _docx_around(text: str, key: str, before: int = 24, after: int = 16) -> str:
    """这一格前后那一截（问模型时摆的原文）。"""
    said = _docx_clean(text, keep=key)
    at = said.find("＿＿")
    if at < 0:
        return said[:before + after]
    start = max(0, at - before)
    return ("…" if start else "") + said[start:at + 2 + after] + ("…" if at + 2 + after < len(said) else "")


def _docx_name(text: str, key: str) -> str:
    """没登记名字的格：取这一格前面、同一句里的那几个字（「甲方代表人：＿＿」→「甲方代表人」）。"""
    import re

    if key in _DOCX_BLANK_NAMES:
        return _DOCX_BLANK_NAMES[key]
    said = _docx_clean(text, keep=key)
    head = said.split("＿＿", 1)[0]
    head = re.split(r"[，。；、,;]", head)[-1].strip(" ：:（(")
    return head[-12:] or key


def _docx_blanks(path) -> list[Blank]:
    """Word 模板上的每一个空（按文档里的先后），程序填的与本厂那几格不问。"""
    import re

    from bll import company

    try:
        from docx import Document

        doc = Document(str(path))
    except Exception as exc:  # noqa: BLE001 - 细节进日志，调用方退回老问法
        import sys

        print(f"[excel_layouts] 读不了 Word 模板空格 {path}: {exc!r}", file=sys.stderr, flush=True)
        return []
    out: list[Blank] = []
    seen: set[str] = set()
    for text in _docx_texts(doc):
        for key in re.findall(r"\{\{([a-zA-Z0-9_]+)\}\}", text):
            if key in seen or key in _MODULE_FILLS or company.is_company_key(key):
                continue
            seen.add(key)
            out.append(Blank(key=key, label=_docx_name(text, key), context=_docx_around(text, key)))
    return out


def _docx_picture(path, *, max_chars: int = 140) -> str:
    """Word 模板的版面摆成文字：带空格的那几段（每段最多 `max_chars` 字）+ 产品表表头。条款正文不摆（几千字，与填表无关）。"""
    try:
        from docx import Document

        doc = Document(str(path))
    except Exception:  # noqa: BLE001 - 给不出版面就退回只给空格清单
        return ""
    lines: list[str] = []
    header = " | ".join(h for h in _docx_header(doc) if h)
    header_done = False
    for text in _docx_texts(doc):
        if not header_done and header and any(h and h in text for h in _docx_header(doc)[:2]):
            lines.append("【产品表】" + header + "（下面逐行是 items）")
            header_done = True
            continue
        if "{{" not in text:
            continue
        said = _docx_clean(text)
        if said:
            lines.append(said[:max_chars] + ("…" if len(said) > max_chars else ""))
    return "\n".join(lines)


#: 版式列角色 ← 料单表（ScanTable）的哪一格。厂里那三张表的「面积」列写的是**该行总面积**
#: （CLAUDE.md 2026-09-07 逐格实测：3130×1415×2 = 8.8579 ㎡），所以取 total_area_m2 不是单片。
#: 单价与金额料单上没有，一律留空——缺值如实说，绝不算一个出来（铁律 3）。
_ROLE_FROM_SCAN = {
    "glass_no": "glass_no",
    "height": "height_mm",
    "width": "width_mm",
    "qty": "qty",
    "area": "total_area_m2",
    "remark": "remark",
}


def rows_from_scan(scan_table, layout: ExcelLayout) -> tuple[list[str], list[list[str]], list[str]]:
    """把**已经人工核对、勾选过**的料单表按版式摆成行。返回 (列名, 行, 要说的话)。

    这条路**一个模型都不叫**（铁律 1）：料单表里每一格都是人核过的原值，再让 qwen 抄一遍
    只会多一次出错机会；更要命的是同一份文件会得到两个不一样的答案，谁也不知道该信哪个。
    版式里料单没有的列（单价、金额）一律留空，不算不补（铁律 3）。
    """
    said: list[str] = []
    rows: list[list[str]] = []
    picked = [r for r in scan_table.detail_rows if r.selected]
    for i, row in enumerate(picked, start=1):
        line: list[str] = []
        for role in layout.roles:
            if role == "seq":
                line.append(str(i))
                continue
            key = _ROLE_FROM_SCAN.get(role, "")
            line.append(row.get(key) if key else "")
        rows.append(line)
    missing = [c for c, r in zip(layout.columns, layout.roles)
               if r not in _ROLE_FROM_SCAN and r != "seq"]
    if missing:
        said.append("料单上没有" + "、".join(f"「{m}」" for m in missing) + "，这几列留空没有填")
    configs = {r.get("product_config") for r in picked if r.get("product_config")}
    if configs:
        said.append("玻璃配置（" + "、".join(sorted(configs)[:3])
                    + ("…" if len(configs) > 3 else "")
                    + "）在这种单据上是「产品名称」分组行、不是一列，这张表里没有它")
    return list(layout.columns), rows, said


def prompt_block(layout: ExcelLayout) -> str:
    """喂给模型的那一段：把列钉死，并说清没有的列怎么办（铁律 3：不编数）。"""
    if not layout.ok or not layout.columns:
        return ""
    cols = "、".join(f"「{c}」" for c in layout.columns)
    # 「编号」那一列填的是每片玻璃自己的编号：客户料单上叫「玻璃编号」、生产加工单上叫「标签」或「楼层编号」
    # （`CONVENTIONS.md` 的同物异名表）。2026-10-25 订货明细组1 真跑：原始表只有「标签」一列，flash 两遍把「编号」整列留 null
    has_no_col = any(_norm_col(c) in ("编号", "玻璃编号") for c in layout.columns)
    return (
        f"这张表要整理成厂里《{layout.title}》的表体版式，表头**必须**恰好是这几列，"
        f"顺序也一样：{cols}。\n"
        "规则：1. 原文里有哪一列就填哪一列，**原文里没有的列一律留 null，绝不算、绝不补、绝不编**；\n"
        "2. 不要增加列、不要改列名、不要合并或拆分列；\n"
        "3. 原文里多出来的信息（箱号、单号这类），放进最后一列——每一行都要带上它自己的箱号或单号这种能区分它的信息，"
        "**几行不许写成一模一样**；最后一列也没有的，就丢掉不要硬塞进别的列。"
        + ("\n4. 「编号」那一列填原文里每片玻璃自己的编号——客户料单上叫「玻璃编号」，生产加工单上叫「标签」或「楼层编号」，"
           "叫法不同是同一样东西，照抄进「编号」。" if has_no_col else "")
    )


def _norm_col(text: str) -> str:
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(text or "")).split())
