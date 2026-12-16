"""格式页「任意文件 → 文字 / Excel」两条出口，以及「图片 / 扫描件 → CAD」的取图辅助。

三层的最后一层（2026-09-16）：`content.read_content`（省 token）→ `ai_convert`（qwen 主线 +
数字回查）→ 这里落文件并登记档案。产物一律写进 `<data_root>/exports`，登记走
`stores.register_export`，`doc_kind='converted'` 而不是缺省的 `export`——交付阶段数的是后者，
转一份 PDF 就把交付判成 done（同 `drawing_sheets` 那条教训）。**不入业务库**：
这两条出的是给人看的文件，不是料单 / 合同数据。

产物的「说明」页写来源、这份文件是什么、哪几页没进来这些事实。
**这里生成的话会原样印进产物与提示条，一律纯文字**（铁律 5）。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」「检查所有页面上的提醒文字，全删」（铁律 12 延伸）：
- 回给界面（也回给模型）的那一句**只说结果**：出到哪个文件、几行几列；「　要注意的：…」「这次按 N 条规则填的」
  「这份是模型从原文读出来再套版式的…」「其中 N 格是你在确认窗里手填的」都不再拼上去（`_money_first` 随之删了）；
- 产物「说明」页里讲模型怎么干的活的那几句（「数字回查只查了…」「没有经过模型」「以下文字里有模型认出来的部分」）删了，
  flags 里别的事实照旧写进去；
- 进度里不再出现「正在让 qwen…」「模型正在抄录…」（整理页有转圈与停止键）。

2026-10-05「临时信息」：整理页那个小文本框里的字经 `notes=` 交进来（`export_content_as` /
`export_doc_with_layout` / `plan_doc_with_layout` / 「其他」那条），由 `read_contents` 并成最后一份；
`src` 可以是空的（只有那段字）。「来源」那一行写出它（`_src_label`），只有它时产物叫「临时信息_…」
（`_src_stem`，经 `export_doc` / `export_table` 的 `stem=` 交进去）。**`export_text_file`（原样纯文字）
不收它**：那一条是零模型把文件里的电子文字原样抽出来，人手写的字本来就是字、抽一遍什么都不多，
混进去还会让产物上那句「文字是从文件里直接抽出来的」变成假话——整理页对它说「临时信息这一次没用上」。
不给 `notes` 的调用方（AI 工具、用例）行为逐字不变。

2026-11-13 用户「整理功能只有转 excel-合同的工作流最完整」（判据同 `docs/claude/阶段/02-格式.md` 一之四）：
- 「其他」（`_plan_custom`）多一个 `template_kind`（空白表是什么单据，人放表后的小窗定的）——交进
  `custom_form.fill_blank_form(kind=)` 挑那一类的规则；填完的缺漏确认窗问两样：表上标签右边空着的格子、
  跑两遍不一样 / 只有一遍填了的格子（两遍的值摆成下拉）。
- 订货明细走 plan（`_plan_table`，`plan_doc_with_layout(layout_key="detail")` 那一支）：`to_table` 跑两遍、
  逐格比一比，不一样的格子清空、摆成下拉问人；落文件 `_render_table`（`render_plan` 的 `kind == "table"` 分支）。
  带「原始表」的工作簿照旧一次写成「最终表」（`planner.is_doc_plan` 不认 detail，由页面那一侧判）。
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from bll import clock, errtext
from bll.formats.ai_convert import AiDoc, AiTable, AiText, extract_text, to_document, to_table
from bll.formats.content import NOTES_NAME, Content, first_page_png, read_contents
from bll.formats.excel_layouts import ExcelLayout, doc_format, load_layout  # noqa: F401 - doc_format 给调用方用

#: 这两条出口登记用的单据类型。别改成 export（交付阶段数的是那个码）
DOC_KIND = "converted"


def _register(conn: sqlite3.Connection | None, path: Path | str) -> None:
    if conn is None or not path:
        return
    from bll.store.stores import register_export

    register_export(conn, str(path), doc_kind=DOC_KIND)


def _out_dir() -> Path:
    from bll.exports import export_root

    return export_root()


def _paths_of(src) -> list[Path]:
    """`src` 可以是一份，也可以是几份（2026-09-18 用户「那就改成接受多份转」）。

    三条出口的签名一直写的是 `src: str | Path`，外面传进来的也一直是一份。现在允许
    传一串，**判据是「是不是字符串 / Path」而不是「是不是列表」**——路径本身就是可迭代的，
    照 `isinstance(src, Iterable)` 判会把一条路径拆成一串单字符。
    """
    if isinstance(src, (str, Path)):
        return [Path(str(src))]
    return [Path(str(p)) for p in src]


def _has_notes(notes) -> bool:
    """临时信息里有没有人写的字：「审单详情里人定的」那一段（2026-12-12，程序照审单详情接上的）不算——只有它时产物上
    不写「另有临时信息」。"""
    from bll.inbox.handoff import without_decided

    return bool(without_decided(str(notes or "")).strip())


def _src_label(src, notes=None) -> str:
    """产物里那句「来源：」。几份的时候**把每一份都列出来**。

    只写第一份的名字，就等于产物上说「来源：A.pdf」而里面其实并着 B 和 C 的内容
    ——那是一句假话，而且拿到产物的人没法回头核对（同本仓反复记的那类）。
    整理页那段「临时信息」也是一份来源（2026-10-05）：并进来了就写出来，只有它时来源就是它。
    """
    items = _paths_of(src)
    if not items:
        return NOTES_NAME if _has_notes(notes) else ""
    if len(items) == 1:
        label = items[0].name
    else:
        label = f"{len(items)} 份文件：" + "、".join(p.name for p in items)
    return f"{label}；另有{NOTES_NAME}" if _has_notes(notes) else label


def _src_stem(src, notes=None) -> str:
    """产物文件名用的那一截（几份时用第一份加份数，免得文件名长得没法看）。
    一份文件都没有、只有临时信息时就叫「临时信息」（2026-10-05）。"""
    items = _paths_of(src)
    if not items:
        return NOTES_NAME if _has_notes(notes) else "转换"
    return items[0].stem if len(items) == 1 else f"{items[0].stem}等{len(items)}份"


def _salvage_doc(content: Content, why: str) -> AiDoc | None:
    """模型那一步没成，但文件里**确实读出了东西**时，兜一份半成品出来。

    2026-09-18 用户：「转格式的时候信息不全也需要能出一张填了一点但是没填完的表，
    不要直接不出了。」在此之前这几条出口是**整趟作废**：模型没整理出表、没读出逐片明细，
    就一个文件都不出，人手里什么都没有——而 `content` 里明明躺着抽出来的全文和几张表。

    **这不违背铁律 3**：铁律 3 禁的是「编一个数填进去」，不是「少填几格」。
    空着的格子仍然空着，**这里一个字都不补**；把读到的原文原样摆进去，
    再把「哪一步没成、为什么」写进 `flags`，读的人一眼看得出这是半成品。

    真的一个字都没读出来时返回 None——那时出一份空表只会让人以为转成功了。
    """
    grids = [(name, rows) for name, rows in (content.grids or []) if rows]
    text = (content.text or "").strip()
    if not grids and not text:
        return None
    tables = [(name, [str(c) for c in rows[0]], [[str(c) for c in r] for r in rows[1:]])
              for name, rows in grids if len(rows) >= 2]
    texts = [("从文件里读到的原文", text)] if text else []
    return AiDoc(
        doc_type=SALVAGE_TYPE,
        tables=tables, texts=texts,
        note="这一份没有整理完：" + why,
        method=content.method or "只抽了文字，没有整理",
        needs_review=True,
        flags=[why,
               "这是半成品：下面摆的是从文件里原样读到的内容，"
               "没有按单据的格式整理过，也没有逐格核对。缺的格子就空着——一个数都没有补。",
               "想要整理好的版本：换一种转法（比如先「提取文字」），"
               "或者把原件补全了再转一次。"],
        ok=True,
    )


#: 半成品（`_salvage_doc`）的 doc_type。结果那一句认它：半成品要说「没整理完」，不能说成「已整理成」
SALVAGE_TYPE = "没整理完的半成品"


def _salvage_said(doc: AiDoc, name: str) -> str:
    """半成品的结果那一句：没整理完、为什么、读到的原文摆进了哪个文件（一句话，2026-10-15）。"""
    return f"{str(doc.note or '这一份没有整理完').rstrip('。')}。读到的原文摆进了 {name}。"


def export_text_file(src: str | Path, *, conn: sqlite3.Connection | None = None,
                     cfg: dict | None = None, out_path: str | Path | None = None,
                     progress: Callable[[str], None] | None = None,
                     should_stop=None, **_ignored) -> tuple[str, str]:
    """提取全部文字 → .txt（utf-8-sig，记事本直接打开不乱码）。返回 (路径, 中文说明)。"""
    content = read_contents(_paths_of(src), drawing_dims=True, should_stop=should_stop)
    if progress is not None:
        progress("已读出文件内容：" + (content.note or ""))
    text = extract_text(content, cfg=cfg, should_stop=should_stop)
    if not text.ok:
        return "", text.note or "没读出文字。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    out = Path(out_path) if out_path else folder / f"{_src_stem(src)}_文字_{clock.stamp()}.txt"
    head = [f"来源：{_src_label(src)}", f"这份文件是：{content.zh}"]
    if text.method:
        head.append(f"读取方式：{text.method}")
    if text.note:
        head.append(f"说明：{text.note}")
    head.extend(f"要注意的：{f}" for f in text.flags)
    body = "\n".join(head) + "\n" + "-" * 40 + "\n" + text.text
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8-sig")
    except OSError as exc:
        return "", f"文字写不进导出目录：{errtext.said(exc)}"
    _register(conn, out)
    return str(out), f"已提取文字：{len(text.text)} 字，出到 {out.name}。"


#: 版式 key → 渲染那种单据的函数名（都在 bll/exports_*，与接单页「导出合同 / 导出订单」同一份代码）
_SHEET_RENDERERS = {
    "contract": ("bll.exports_contract_xls", "render_contract_with_detail_sheet"),
    "contract_flat": ("bll.exports_contract_xls", "render_contract_flat_sheet"),
    "order": ("bll.exports_order_xls", "render_order_sheet"),
    "statement": ("bll.exports_statement_xls", "render_statement_sheet"),
    "statement_plain": ("bll.exports_statement_xls", "render_statement_plain_sheet"),
    # 大合同（2026-11-01）：模板是 Word，只出得了 Word（`doc_format`）
    "big_contract": ("bll.exports_big_contract", "render_big_contract"),
}

#: 有独立文书渲染器的那几种版式 = **整份文书**（模板本身就是 xlsx，只出得了 Excel；大合同是 docx，只出得了 Word；
#: 走的是「qwen 填表单 → 套厂里那份真模板」那条路，不是通用摆表）。
#: 界面上有三处要按它分支，**判据只此一份**——各写一份的下场是加一种单据时
#: 修了一处、另外两处还错着（2026-09-17 加对账单时差点又这样）。
DOC_LAYOUTS = frozenset(_SHEET_RENDERERS)

#: 本厂新建的出单格式里走「填 → 问缺漏 → 落文件」那一条的几种底子（2026-12-03，`company_templates.BASES`）
_DOC_BASES = ("contract", "order", "statement", "")


def is_doc_layout(key: str) -> bool:
    """**整份文书**（有独立渲染器的那几种，外加本厂新建、照合同 / 订单 / 对账单或不照哪种填的出单格式，2026-12-03）。
    判「这一条走不走整份文书那条路」一律问它，别再写 `in DOC_LAYOUTS`——那一份是固定的，看不见本厂新建的格式。"""
    key = str(key or "")
    if key in DOC_LAYOUTS:
        return True
    try:
        from bll.formats import company_templates as ct

        if not ct.is_new_key(key):
            return False
        rec = ct.record_for(key)
    except Exception:  # noqa: BLE001 - 读不到就当没有
        return False
    return rec is not None and rec.replaced and rec.base in _DOC_BASES


def company_renderer(layout_key: str):
    """这一种版式由这家公司自己的模板填时，交回一个同原渲染器签名的函数（`render(data, values, out_path=, allow_empty=)`，
    回 (路径, 缺项, 说明)）；不归公司管交回 None（调用方照原来那个渲染器）。
    **换过的取不到模板文件就抛 ValueError（中文原因），绝不退回随程序发的那一份**（那等于把别家的抬头印到这家的单子上）。"""
    from bll.formats import company_templates as ct

    got = ct.resolve(layout_key)
    if not got.company:
        return None
    if got.path is None:
        raise ValueError(got.said or f"本厂的「{ct.display_name(layout_key)}」格式文件{ct.NOT_HERE}。")
    from bll import exports_template

    path, rec = got.path, got.record
    base = ct.base_of(layout_key)

    def render(data, values, *, out_path=None, allow_empty=True, **_kw):
        return exports_template.render(path, base=base, data=data, values=values, title=rec.title,
                                       out_path=out_path, layout=layout_key, kind_zh=rec.title,
                                       allow_empty=allow_empty)

    return render


def layout_title(key: str) -> str:
    """版式的中文名（说话用）：本厂起的名字 → `_LAYOUT_ZH` → 键本身。"""
    try:
        from bll.formats import company_templates as ct

        rec = ct.record_for(key)
        if rec is not None and rec.replaced and rec.name:
            return rec.name
        if ct.is_new_key(key):
            return ct.display_name(key)
    except Exception:  # noqa: BLE001
        pass
    return _LAYOUT_ZH.get(key, key)


#: 「其他」：人自己放一份空白表当版式（2026-09-20 用户）。不在 `DOC_LAYOUTS` 里
#: ——它没有固定模板、也没有独立渲染器，走 `bll/formats/custom_form` 那条逐格填的路。
CUSTOM_LAYOUT = "other"

#: 外协单（2026-11-23 用户：「整理功能的转excel里面要加上外协单选项」）。不在 `DOC_LAYOUTS` 里——它不是另一种要模型填的
#: 版式：先照加工承揽合同那一条填一遍（同一份规则、算价、写法整理、跑两遍），落文件时照人在确认窗里勾的那几片派生成
#: 《外协加工单》（`bll/inbox/outsource_doc` + `bll/exports_outsource_xls`，零模型）。键同合同预览那一项（`doc_preview.OUTSOURCE`）。
OUTSOURCE_LAYOUT = "outsource"

#: 报价单（2026-11-28 用户：「现在整理功能需要保证两个格式能转：一个是外协单，一个是报价单。需要保证双端都能做。」）。
#: 同外协单不在 `DOC_LAYOUTS` 里：先照加工承揽合同那一条填一遍（同一份规则、算价、写法整理、跑两遍），落文件时由程序并成
#: 一种产品一行、没写价的照价目表补（`bll/formats/quote_sheet` + `bll/exports_quote_sheet`，零模型）。Word 与 Excel 两种
#: （用户拍板「都出」），键各一个——转换那一条只交版式键、不交目标，出什么文件由键定（同大合同只出 Word 那条口径）。
QUOTE_LAYOUT = "quote"
QUOTE_WORD_LAYOUT = "quote_word"
QUOTE_FORMATS = {QUOTE_LAYOUT: "xlsx", QUOTE_WORD_LAYOUT: "docx"}
#: 价格确认书（联动调价，2026-12-15）：同 `planner.WL_PRICE`（用例钉着）
WL_PRICE_LAYOUT = "wl_price"


@dataclass
class DocPlan:
    """**还没落文件**的一份单据：qwen 已经填完，等人确认缺漏（2026-09-20 用户第 1 条）。

    为什么要把「填」和「落文件」劈开：填要调模型，几十秒，必须在线程里；而「缺了哪几格，
    要不要就这样出」得问人，弹窗只能在 GUI 线程上。劈开之后线程只管填，主线程拿着
    `asks` 弹一次窗，把人补的值并回 `values` 再渲染——渲染是纯 openpyxl，快，
    接单页那条路本来就在主线程上做。

    `asks` = **模板上有这一格、而模型没填出来**的那些（key, 表上的标签, 现在的值）。
    判据是确定性的（扫模板的 `{{key}}`，减掉模块自己填的那几格），不是让模型自评缺不缺。
    """

    kind: str = "layout"          # layout = 厂里那几种版式；custom = 人放进来的空白表；table = 订货明细（2026-11-13 跑两遍）；
    #                               outsource = 外协单（2026-11-23：`form` 是照合同填好的那一份，落文件时照人勾的派生）
    layout_key: str = ""
    title: str = ""
    form: object = None           # FormResult（layout）/ CustomFill（custom）
    blank: object = None          # custom 那条的 BlankForm
    #: table 那条（订货明细）整理出来的表，与「说明」页要用的原文、来源（2026-11-13）
    table: object = None
    content: object = None
    source_label: str = ""
    stem: str = ""
    asks: list = field(default_factory=list)      # [(key, label, value)]
    flags: list = field(default_factory=list)
    ok: bool = False
    note: str = ""
    #: 「我的记忆」（2026-10-06）：按记忆预填的空格（格 → 值）、能勾「以后都这样」的格、这一单认出的需方
    remembered: dict = field(default_factory=dict)
    rememberable: list = field(default_factory=list)
    customer: str = ""
    #: 程序规则预填的本厂写法（2026-10-09）：格 → 值。确认窗里那一行名字后面标「（本厂缺省）」——
    #: 那是厂里定下的写法，不是猜的；人改了照人填的，清空了就不补
    factory: dict = field(default_factory=dict)
    #: 跑两遍比一比（2026-10-23，`bll/formats/twice.py`）：两遍不一样的那几格 → 两遍各自给的值。确认窗里那一格摆成下拉，
    #: **一个都不替人选**（铁律 3），人挑一个、自己写、或者留空
    choices: dict = field(default_factory=dict)
    #: 几份委外单分开出单据时这一份是哪一张的委外单号（2026-10-16，`plan_docs_with_layout`）；一份时空着。
    #: 2026-10-23 起「订单号」专指本厂 ERP 的 JX 号，这一格原先也叫 order_no、容易混，改名 outsource_no
    outsource_no: str = ""
    #: 编号对照图（2026-10-21，`bll/dwg/bubbles`）：原文里有图纸、程序在图上数出了孔或门夹时，填表那一半（线程里）
    #: 顺手把图纸画成一份带编号圈的 PDF，先放临时文件；落单据（`render_plan`）时挪到单据旁边、登记。
    #: 画不出来时 `bubbles_note` 是原因（接在落单据那一句结果后面）
    bubbles_pdf: str = ""
    bubbles_note: str = ""
    #: 程序规则「合同上的格子没写时」预填的那几格（2026-11-01 大合同，`program.field_defaults`）：格 → 本厂的写法。
    #: 确认窗里标「（本厂缺省）」（并进 `factory`）；不弹窗的那条路（对话、用例）照它填
    defaults: dict = field(default_factory=dict)
    #: 程序从原件里定下的、模板上不是空格的几样（大合同说明第 1 条的一口价 / 开口价、含不含税、含不含运费）：
    #: 落单据时并进 values，人在确认窗里答了的照人答的
    fixed: dict = field(default_factory=dict)
    #: 落单据那一刻**真印出去的**那一份（`render_plan` 算完人补的、两遍重算的、程序定下的之后挂回来，2026-11-02）：
    #: 整理页右键「录入 ERP…」存待录入单要的是它，不是填表那一刻的 `form.data`（那时人还没在缺漏确认窗里补）。没落过是 None
    final_values: dict | None = None
    final_data: dict | None = None
    #: 外协单那一条（2026-11-23）：存着的那份工艺参数表（`process_review.stored`，填表那条线程里读一次；没有是 None），
    #: 落文件、摆确认窗时照它给合同那几行现判一遍工艺审核（零模型），判「外协」的缺省勾着
    plant: object = None
    #: 报价单那一条（2026-11-28）：填表那条线程里读好的价目表那一份（`quote_sheet.load_tables`；读不出 / 没有是 None——
    #: 那时没写价的那几种一律问人），落文件时照它给单价还空着的那几片补价（零模型）；`quote_sources` = 确认窗里单价那几问
    #: 的键 → 产品名称
    quote_tables: object = None
    quote_sources: dict = field(default_factory=dict)
    #: 订货明细那一条（2026-12-03）：面积和宽 × 高 × 数量对不上、确认窗里问了的那几行 → 落文件时照人挑的写面积、算金额要的那几样
    #: （`_table_area_asks`）
    area_rows: dict = field(default_factory=dict)
    #: 订货明细两遍里只在第二遍有的那几行（2026-12-04，`_table_row_asks`）：人选了「列上」落文件时加在最后
    add_rows: list = field(default_factory=list)


def _plan_asks(form, layout: ExcelLayout) -> list[tuple[str, str, str]]:
    """模板上有、模型没填出来的那几格，跑两遍时两遍不一样的另外几格（2026-10-23，`twice`），
    加上程序执行的规则要问人的那几项（加工要求里原件没写的工序，2026-10-09）。
    `_MODULE_FILLS` 已在 `template_blanks` 里剔掉。"""
    from bll.formats.ai_form import PROGRAM_ASK
    from bll.formats.excel_layouts import template_blanks

    values = getattr(form, "values", {}) or {}
    # 程序规则「合同上的格子没写时」（2026-11-01）：原件没写的那几格预填本厂的写法
    defaults = getattr(form, "field_defaults", None) or {}
    out: list[tuple[str, str, str]] = []
    for blank in template_blanks(layout):
        if str(values.get(blank.key) or "").strip():
            continue
        out.append((blank.key, blank.label or blank.key, str(defaults.get(blank.key) or "")))
    twice = getattr(form, "twice", None)
    for key, label in (getattr(twice, "asks", None) or []):
        out.append((key, label, ""))
    # 落地前核对要多问的几格（2026-10-25，需方像散户写法）：模板上那一格的名字照模板叫，值在 `plan.choices` 里
    asked = {k for k, _label, _v in out}
    labels = {b.key: (b.label or b.key) for b in template_blanks(layout)}
    for key, label, _choices in getattr(form, "soft_asks", None) or []:
        if key not in asked:
            out.append((key, labels.get(key) or label or key, ""))
            asked.add(key)
    for ask in getattr(form, "program_asks", []) or []:
        out.append((PROGRAM_ASK + ask.name, ask.name, ask.prefill))
    # 副框米数（2026-10-27，`ai_form._ensure_frame_extras`）：原文没写粘哪几条边，空着问、下拉里摆几种粘法各算出来的数
    frame = getattr(form, "frame_ask", None)
    if frame:
        out.append((frame[0], frame[1], ""))
    # 产品名称里有一层程序认不出的（2026-11-01 比对组组10「…+125R+…」，`ai_form._config_asks`）：编辑框空着开，
    # 下拉里是印出来的那一份；留空照它印
    for key, label, _choices in getattr(form, "config_asks", None) or []:
        out.append((key, label, ""))
    # 附加计费按个收、没写几个（2026-11-05 比对组组11「木箱包装300元/个」，`ai_form._extra_qty_asks`）：空着问
    for key, label, _choices in getattr(form, "extra_asks", None) or []:
        out.append((key, label, ""))
    return out


def plan_doc_with_layout(src: str | Path, *, layout_key: str,
                         template: str | Path | None = None,
                         cfg: dict | None = None,
                         progress: Callable[[str], None] | None = None,
                         should_stop=None, notes: str | None = None, reviewed=None,
                         scope: str = "", bubbles: bool = True, order_no: str = "",
                         template_kind: str = "",
                         **_ignored) -> DocPlan:
    """读文件 + 让 qwen 填表单，**到此为止不落文件**。慢的那一半都在这里，放线程里跑。

    `order_no`（2026-10-23 只用订单号）：这份单据是给哪一单开的，那一单的订单号（JX 号）——印进合同上「合同号」
    那一格，程序填、不问模型、不进缺漏确认窗；不给就空着（`ai_form.fill_doc_form`）。
    `notes`：整理页那段「临时信息」（2026-10-05），并进原文当最后一份；不给 = 老行为。
    `reviewed`：人在逐格核对窗里核过的料单表（2026-10-06），逐片明细用它，见 `fill_doc_form`。
    `bubbles`：原文里的图纸上程序数出了孔或门夹时，另画一份编号对照图（2026-10-21，见 `DocPlan.bubbles_pdf`）；
    试规则那条（`bll/rules/trial`）不要它。
    `template_kind`（2026-11-13）：「其他」那条的空白表是什么单据（人放表后的小窗定的版式 key），
    按它挑那一类的 AI 规则；空 = 只带「都适用」的（老行为）。"""
    if layout_key == CUSTOM_LAYOUT:
        return _plan_custom(src, template, cfg=cfg, progress=progress, should_stop=should_stop,
                            notes=notes, order_no=order_no, template_kind=template_kind)
    if layout_key == OUTSOURCE_LAYOUT:
        return _plan_outsource(src, cfg=cfg, progress=progress, should_stop=should_stop, notes=notes,
                               reviewed=reviewed, scope=scope)
    if layout_key in QUOTE_FORMATS:
        return _plan_quote(src, layout_key=layout_key, cfg=cfg, progress=progress, should_stop=should_stop,
                           notes=notes, reviewed=reviewed, scope=scope, order_no=order_no)
    if layout_key == WL_PRICE_LAYOUT:
        return _plan_wl_price(src, cfg=cfg, progress=progress, should_stop=should_stop, notes=notes)
    if layout_key == "detail":
        # 订货明细（2026-11-13 用户：与转 excel-合同的工作流一致）：跑两遍 → 不一样的格子问人 → 落文件
        return _plan_table(src, cfg=cfg, progress=progress, should_stop=should_stop, notes=notes)

    from bll.formats.ai_form import fill_doc_form

    plan = DocPlan(layout_key=layout_key, title=layout_title(layout_key))
    content = read_contents(_paths_of(src), notes=notes, drawing_dims=True, should_stop=should_stop)
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}")
    form = fill_doc_form(content, layout_key, cfg=cfg, should_stop=should_stop,
                         reviewed=reviewed, scope=scope, order_no=order_no)
    plan.form = form
    if not form.ok:
        plan.note = form.note or "没填出这份单据。"
        return plan
    plan.flags = list(form.flags)
    layout = load_layout(layout_key)
    if layout.ok:
        plan.asks = _plan_asks(form, layout)
    from bll.formats.ai_form import PROGRAM_ASK

    field_defaults = getattr(form, "field_defaults", None) or {}
    plan.defaults = {k: v for k, _label, v in plan.asks if k in field_defaults and v}
    plan.factory = {k: v for k, _label, v in plan.asks if (k.startswith(PROGRAM_ASK) or k in plan.defaults) and v}
    asked = {k for k, _label, _v in plan.asks}
    plan.choices = {k: list(v) for k, v in (getattr(getattr(form, "twice", None), "choices", None) or {}).items()
                    if k in asked and v}
    if layout_key == "big_contract":
        _plan_big_contract(plan, form, content)
        asked = {k for k, _label, _v in plan.asks}
    for key, _label, choices in getattr(form, "soft_asks", None) or []:
        if key in asked and choices and key not in plan.choices:
            plan.choices[key] = list(choices)
    frame = getattr(form, "frame_ask", None)
    if frame and frame[0] in asked and frame[2]:
        plan.choices[frame[0]] = list(frame[2])
    for key, _label, choices in getattr(form, "config_asks", None) or []:
        if key in asked and choices:
            plan.choices[key] = list(choices)
    # 面积和宽 × 高 × 数量对不上的那几问（2026-12-03，`ai_form._area_asks`）：下拉里是原件写的与算出来的两个数
    for key, _label, choices in getattr(form, "extra_asks", None) or []:
        if key in asked and choices:
            plan.choices[key] = list(choices)
    _apply_memory(plan, form, layout_key)
    if bubbles:
        _plan_bubbles(plan, content, should_stop=should_stop, progress=progress)
    plan.ok = True
    return plan


# ---------------------------------------------------------------- 外协单（2026-11-23）

def _plan_outsource(src, **kwargs) -> DocPlan:
    """外协单：先照加工承揽合同那一条填一遍，**不另起一套填法**（2026-11-21「调用整理功能、共用 AI 规则」）。

    合同上才有的那几格（合同号、定金、提货方式、交货时间、单价…）外协单上没有，不问；逐片的那几格（两遍不一样的宽高数量编号、
    产品名称里认不出的一层）照问——外协单的行就是从这几行里挑的。编号对照图是合同那一份的，这一条不画。
    哪几片外协、外协厂家与单价这些由人在确认窗里定（`outsource_choice` 摆、`render_plan(outsource=)` 收）。"""
    from bll.exports_outsource_xls import TITLE
    from bll.formats.ai_form import CELL_ASK, CONFIG_ASK
    from bll.formats.twice import TWICE_ASK

    from bll.formats import company_templates as ct

    plan = plan_doc_with_layout(src, layout_key="contract", bubbles=False, **kwargs)
    plan.kind, plan.layout_key = "outsource", OUTSOURCE_LAYOUT
    plan.title = layout_title(OUTSOURCE_LAYOUT) if ct.replaced(OUTSOURCE_LAYOUT) else TITLE
    if not plan.ok:
        return plan

    def about_rows(key: str) -> bool:
        # 逐片那几问：两遍不一样的格、两遍里只在一遍有的行（2026-12-04）、原文里找不到清掉了的格（2026-12-04）
        return str(key).startswith((TWICE_ASK + "items.", TWICE_ASK + "rows.", CONFIG_ASK, CELL_ASK))

    plan.asks = [a for a in plan.asks if about_rows(a[0])]
    plan.choices = {k: v for k, v in plan.choices.items() if about_rows(k)}
    plan.remembered, plan.rememberable, plan.factory, plan.defaults, plan.fixed = {}, [], {}, {}, {}
    plan.plant = _plant_record()
    return plan


def _plant_record():
    """存着的那份工艺参数表（工艺审核逐片判用的，`process_review.stored`）。工艺审核关着、连不上库、还没读出来过都回 None
    ——那时每一行「判断不了」，确认窗里一行都不缺省勾，人自己勾。在填表那条线程里读（一条查询）。"""
    try:
        from bll.inbox import process_review
        from bll.inbox.config import inbox_settings
        from bll.store import db

        if not process_review.enabled(inbox_settings()):
            return None
        conn = db.connect()
    except Exception:  # noqa: BLE001 - 没有参数表不拦出单
        return None
    try:
        return process_review.stored(conn)
    except Exception:  # noqa: BLE001
        return None
    finally:
        conn.close()


def _outsource_base(plan: DocPlan, filled: dict | None) -> tuple[dict, dict]:
    """外协单的底子：照合同填好的那一份；人在缺漏确认窗里补的逐片格子并进去、整个重算（同 `render_plan` 那一段）。"""
    form = plan.form
    values = dict(getattr(form, "values", {}) or {})
    data = dict(getattr(form, "data", {}) or {})
    got = {k: str(v).strip() for k, v in (filled or {}).items() if str(v or "").strip()}
    if got:
        from bll.formats.ai_form import rebuild

        again = rebuild(form, got)
        if again is not None:
            values, data = dict(again[0]), dict(again[1])
    return data, values


def _outsource_made(plan: DocPlan, filled: dict | None, answer: dict | None):
    """(`outsource_doc.Made`)：底子 + 照这几行现判的工艺审核 + 人在确认窗里定的（没给就是工艺审核的缺省）。"""
    from bll.exports_piece_sheet import build_requirements
    from bll.inbox import outsource_doc

    data, values = _outsource_base(plan, filled)
    items = [it for it in (data.get("items") or []) if isinstance(it, dict)]
    review = (outsource_doc.review_for(items, said=[build_requirements(data, values)[0]], record=plan.plant)
              if plan.plant is not None else None)
    edits = outsource_doc.apply_answer({}, answer)[0] if answer else {}
    return outsource_doc.collect(data, values, review=review, edits=edits, priced=True)


def outsource_choice(plan: DocPlan, filled: dict | None = None):
    """整理页外协单的确认窗要摆的那一份（`outsource_doc.Choice`）：合同那几行、工艺审核对每一行的结论（判外协的缺省勾着）、
    抬头那几格。`filled` = 人刚在缺漏确认窗里补的逐片格子（没弹过是 None）。不是外协单那一条回 None。"""
    if getattr(plan, "kind", "") != "outsource" or not getattr(plan, "ok", False):
        return None
    return _outsource_made(plan, filled, None).choice


def _render_outsource(plan: DocPlan, *, conn, out_path, filled: dict | None, outsource: dict | None) -> tuple[str, str]:
    """外协单落文件：`outsource` = 人在确认窗里定的（`outsource_doc.apply_answer` 认的那个样子）；None = 没弹窗的那条路
    （用例、离屏），照工艺审核判外协的那几行出。一行都没勾不出文件、照实说。"""
    from bll.exports_outsource_xls import render_outsource_sheet

    made = _outsource_made(plan, filled, outsource)
    if not made.ok:
        return "", made.said
    try:
        # 换过外协单的厂照它自己那一份模板填（2026-12-03）；行与抬头还是外协单那一份挑出来的（卖给客户的价一格不带）
        render = company_renderer(OUTSOURCE_LAYOUT) or render_outsource_sheet
        out, _missing, note = render(made.data, made.values, out_path=out_path)
    except (PermissionError, ValueError, OSError) as exc:
        return "", errtext.said(exc)
    _register(conn, out)
    return str(out), f"已按《{plan.title}》的版式出好：{note}"


# ---------------------------------------------------------------- 报价单（2026-11-28）

def _quote_tables(customer: str):
    """报价单要的价目表那一份（`quote_sheet.load_tables`，这一单的需方认得出就挑那一家的价目表）。在填表那条线程里读；
    读不出（库连不上、表不在）回 None——没写价的那几种就一律问人，不拦出单。"""
    try:
        from bll.formats import quote_sheet
        from bll.store import db

        conn = db.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"[quote] 价目表没读成（库没连上）：{exc!r}", file=sys.stderr, flush=True)
        return None
    try:
        return quote_sheet.load_tables(conn, customer=customer)
    except Exception as exc:  # noqa: BLE001 - 价目表读不出：没写价的那几种问人
        print(f"[quote] 价目表没读成：{exc!r}", file=sys.stderr, flush=True)
        return None
    finally:
        conn.close()


def _plan_quote(src, *, layout_key: str, **kwargs) -> DocPlan:
    """报价单：先照加工承揽合同那一条填一遍，**不另起一套填法**（同外协单）。

    确认窗里只问报价单上用得着的：逐片那几格（两遍不一样的宽高数量编号、产品名称里认不出的一层——报价单的行就是从这几行并的）、
    单价（原件没写、价目表也算不出的那几种，一种一问）、客户（TO）、联系人与联系电话、有效期（程序规则「合同上的格子没写时」
    预填了就标「本厂缺省」）。合同上才有的那几格（合同号、交期、定金、提货方式、加工要求里的工序…）不问。
    没有看价权限在这一步就停下（报价单整张都是价，读价目表之前先判）。"""
    from bll.exports_contract import require_price_permission
    from bll.formats import quote_sheet
    from bll.formats.ai_form import AREA_ASK, CELL_ASK, CONFIG_ASK
    from bll.formats.twice import TWICE_ASK

    plan = plan_doc_with_layout(src, layout_key="contract", bubbles=False, **kwargs)
    plan.kind, plan.layout_key, plan.title = "quote", layout_key, quote_sheet.TITLE
    if not plan.ok:
        return plan
    try:
        require_price_permission()
    except PermissionError as exc:
        plan.ok, plan.note = False, str(exc)
        return plan

    def about_rows(key: str) -> bool:
        # 面积对不上的那几问（2026-12-03）也问：报价单上每种产品的面积是这几行加起来的
        return str(key).startswith((TWICE_ASK + "items.", TWICE_ASK + "rows.", CONFIG_ASK, AREA_ASK, CELL_ASK))

    form = plan.form
    values = dict(getattr(form, "values", {}) or {})
    data = dict(getattr(form, "data", {}) or {})
    plan.quote_tables = _quote_tables(str(values.get("customer") or "").strip())
    rows = [a for a in plan.asks if about_rows(a[0])]
    items = quote_sheet.priced_items(data, plan.quote_tables)
    prices, plan.quote_sources = quote_sheet.price_asks(items)
    defaults = {k: str(v) for k, v in (getattr(form, "field_defaults", None) or {}).items()
                if k == "valid_days" and str(v or "").strip()}
    head = [(key, label, defaults.get(key, "")) for key, label in quote_sheet.ASK_LABELS.items()
            if not str(values.get(key) or "").strip()]
    plan.asks = rows + prices + head
    plan.choices = {k: v for k, v in plan.choices.items() if about_rows(k) or k == "customer"}
    plan.remembered, plan.rememberable, plan.fixed = {}, [], {}
    plan.defaults = dict(defaults)
    plan.factory = dict(defaults)
    _apply_memory(plan, form, layout_key)
    return plan


def _plan_wl_price(src, *, cfg=None, progress=None, should_stop=None, notes=None) -> DocPlan:
    """价格确认书（联动调价，2026-12-15，`bll/formats/wl_price_doc`）：过了闸才读框里的东西，模型只抄下单日期与原片价 B，
    读不出的、几份台账挑哪一份在确认窗里问。`plan.form` 是读出来的那一份（`wl_price_doc.Reading`）。"""
    from bll.formats import wl_price_doc as wl

    plan = DocPlan(kind="wl_price", layout_key=WL_PRICE_LAYOUT, title=wl.NAME)
    why = wl.gate()
    if why:
        plan.note = why
        return plan
    paths = _paths_of(src) if src else []
    content = None
    if paths or str(notes or "").strip():
        content = read_contents(paths, notes=notes, should_stop=should_stop)
        if progress is not None:
            progress(f"已读出文件内容：{content.note or ''}")
    reading, why = wl.plan(content, cfg=cfg, should_stop=should_stop)
    if reading is None:
        plan.note = why
        return plan
    plan.form = reading
    plan.asks, plan.choices = wl.asks(reading)
    plan.ok = True
    return plan


def _render_quote(plan: DocPlan, *, conn, out_path, filled: dict | None) -> tuple[str, str]:
    """报价单落文件：人在缺漏确认窗里补的逐片格子并进去、整个重算（同外协单），单价那几问填进那几种产品，还空着的照价目表补，
    再并成一种产品一行，按键出 Word 或 Excel。"""
    from bll.exports_quote_sheet import render_quote
    from bll.formats import quote_sheet

    data, values = _outsource_base(plan, filled)
    got = {k: str(v).strip() for k, v in (filled or {}).items() if str(v or "").strip()}
    defaults = dict(getattr(plan, "defaults", {}) or {})
    made = quote_sheet.collect(data, values, tables=plan.quote_tables, answers=got, sources=plan.quote_sources,
                               defaults=defaults)
    plan.final_values, plan.final_data = dict(made.values), {"rows": [vars(r) for r in made.rows]}
    try:
        out, _missing, note = render_quote(made, fmt=QUOTE_FORMATS.get(plan.layout_key, "xlsx"), out_path=out_path,
                                           project=str(values.get("project_name") or ""))
    except (PermissionError, ValueError, OSError) as exc:
        return "", errtext.said(exc)
    _register(conn, out)
    said = f"已按《{plan.title}》的版式出好：{len(made.rows)} 种产品"
    return str(out), said + (f"，{note}" if note else "") + "。"


def _plan_big_contract(plan: DocPlan, form, content) -> None:
    """大合同（2026-11-01，`bll/exports_big_contract.py`）：模板上不是空格、要人定的两样在确认窗里多问——
    提货方式（方式 1 / 方式 2，没定时）与说明第 1 条一口价还是开口价（原件没说时；用户拍板「原件说了照原件，没说问人」），
    两问都只摆下拉、编辑框空着开（铁律 3）。验收人员那一格的下拉里摆接货人（员工那份两处写的是同一个人），不替人填。
    原件里认得出的说明第 1 条那几样放进 `plan.fixed`，落单据时并进 values。"""
    from bll import exports_big_contract as big

    values = getattr(form, "values", {}) or {}
    source = str(getattr(content, "text", "") or "")
    plan.fixed = big.price_fixed(source)
    asked = {k for k, _label, _v in plan.asks}
    mode = str(values.get("delivery_mode") or "").strip()
    if mode not in big.SHIP_MODES and not any(k.endswith("delivery_mode") for k in asked):
        plan.asks.append((big.ASK_DELIVERY, "提货方式", ""))
        plan.choices[big.ASK_DELIVERY] = list(big.SHIP_CHOICES)
    if big.ASK_PRICE not in plan.fixed:
        choices = big.price_choices(source, mode)
        if choices:
            plan.asks.append((big.ASK_PRICE, "单价说明", ""))
            plan.choices[big.ASK_PRICE] = choices
    receiver = str(values.get("receiver") or "").strip()
    if receiver and "acceptor" in asked and "acceptor" not in plan.choices:
        plan.choices["acceptor"] = [receiver]


def _plan_bubbles(plan: DocPlan, content, *, should_stop=None, progress=None) -> None:
    """原文里的图纸上程序数出了孔或门夹（`bll/dwg/features`）：把那几份图纸画成一份编号对照图，先放临时文件。

    一片轮廓一个号、孔「孔1」…、门夹「夹1」…（`bubbles.for_figures`）；合同是要签字的版式，不往里加列，
    这一份的清单就是 PDF 的书签。没数出孔也没数出门夹就不画（不出一张空图）。不抛。
    """
    parts = list(getattr(content, "parts", None) or []) or [content]
    groups: list = []
    sources: list[str] = []
    for part in parts:
        figs = list(getattr(getattr(part, "features", None), "figures", None) or [])
        path = str(getattr(part, "path", "") or "")
        if figs and path:
            groups.append((len(sources), figs))
            sources.append(path)
    if not any(f.holes or f.clamps for _src, figs in groups for f in figs):
        return
    from bll.dwg import bubbles

    plan.bubbles_pdf, plan.bubbles_note = bubbles.make(
        sources, bubbles.for_figures(groups), names=[Path(p).name for p in sources],
        should_stop=should_stop, progress=progress)


def _attach_bubbles(plan: DocPlan, out, conn) -> str:
    """落单据之后：编号对照图挪到单据旁边、登记。返回接在结果句后面的那一句（可能是空串）。"""
    tmp, why = plan.bubbles_pdf, plan.bubbles_note
    plan.bubbles_pdf = plan.bubbles_note = ""
    if not (tmp or why):
        return ""
    from bll.dwg import bubbles

    return bubbles.attach(tmp, why, out, conn=conn)


def discard_plan(plan) -> None:
    """一份填好的单据不落文件了（人点「先不出」、队里拿掉、退出时还待补）：它挂着的临时文件（编号对照图）删掉。
    不抛。（2026-10-21 复核：原先只有渲染出错那两条路删，别的路留在系统临时目录里）"""
    if isinstance(plan, DocPlan):
        _drop_bubbles(plan)


def _drop_bubbles(plan: DocPlan) -> None:
    """单据没落成：临时的编号对照图删掉。"""
    if plan.bubbles_pdf:
        try:
            Path(plan.bubbles_pdf).unlink()
        except OSError:
            pass
    plan.bubbles_pdf = plan.bubbles_note = ""


def plan_docs_with_layout(src, *, layout_key: str, progress: Callable[[str], None] | None = None,
                          should_stop=None, **kwargs) -> list[DocPlan]:
    """几份委外单一起转时**一份委外单一份单据**（2026-10-16 用户拍板，`order_split`），别的情形就一份。

    每一份照常走 `plan_doc_with_layout`；不是委外单的那几份（扫描件、图纸、截图）每一份都带上，
    并告诉模型这一份只开哪一张委外单（`scope`）。「其他」版式不拆（人放进来的空白表就一张）；
    订货明细也不拆（2026-11-13 起它走 plan，原先的一次出表不拆）。"""
    from bll.formats.order_split import split_by_order

    groups = (split_by_order(_paths_of(src)) if is_doc_layout(layout_key) else [("", _paths_of(src))])
    if len(groups) <= 1:
        return [plan_doc_with_layout(src, layout_key=layout_key, progress=progress,
                                     should_stop=should_stop, **kwargs)]
    kwargs.pop("reviewed", None)            # 核过的料单表只对单独一份文件
    # 几张委外单各出一份合同：每一份该是 ERP 里哪一单、印哪个订单号，程序不知道——「合同号」那一格一律空着
    # （印同一个号就是几份合同号相同，2026-10-23）
    kwargs.pop("order_no", None)
    plans: list[DocPlan] = []
    for i, (outsource_no, files) in enumerate(groups, 1):
        if should_stop is not None and should_stop():
            break

        def _said(text: str, i=i, outsource_no=outsource_no) -> None:
            if progress is not None:
                progress(f"第 {i} 份 / 共 {len(groups)} 份（委外单 {outsource_no}）：{text}")

        plan = plan_doc_with_layout([str(p) for p in files], layout_key=layout_key, progress=_said,
                                    should_stop=should_stop, scope=outsource_no, **kwargs)
        plan.outsource_no = outsource_no
        plans.append(plan)
    return plans


def _apply_memory(plan: DocPlan, form, layout_key: str) -> None:
    """「我的记忆」里的常用值预填空着的格、标出哪几格能勾「以后都这样」（2026-10-06）。

    用户拍板「临时信息 > 原件 > 记忆」：只填**空着的**格（`asks` 本来就只有模型没填出来的那几格），
    值是这个人自己以前确认过的，不是猜的。常用值从不发给模型。没登录 / 没有记忆一律不动。"""
    try:
        from bll.knowledge import memory

        owner = memory.who()
        if not owner:
            return
        plan.customer = str((getattr(form, "values", {}) or {}).get("customer") or "").strip()
        keys = [k for k, _label, _v in plan.asks]
        plan.rememberable = [k for k in keys if memory.rememberable(k, customer=plan.customer)]
        pages, _why = memory.load_mine(None)
        picked = memory.select(pages, owner=owner, feature="format", layout=layout_key,
                               customer=plan.customer)
        plan.remembered = {k: v for k, v in picked.values.items()
                           if k in keys and memory.rememberable(k, customer=plan.customer)}
        plan.asks = [(k, label, plan.remembered.get(k, value)) for k, label, value in plan.asks]
    except Exception as exc:  # noqa: BLE001 - 记忆取不到不该拦住出单
        import sys

        print(f"[memory] 预填常用值没成: {exc!r}", file=sys.stderr, flush=True)


def _plan_custom(src: str | Path, template: str | Path | None, *, cfg: dict | None,
                 progress: Callable[[str], None] | None, should_stop,
                 notes: str | None = None, order_no: str = "",
                 template_kind: str = "") -> DocPlan:
    """「其他」：人放进来的那张空白表当版式，让 qwen 逐格填。

    `template_kind`（2026-11-13）：这张表是什么单据（人放表后的小窗定的版式 key），按它挑那一类的
    AI 规则；空 = 只带「都适用」的（老行为）。填完与转 excel-合同同形：跑两遍、标签右边空着的格子
    与两遍不一样的格子摆进缺漏确认窗问人。"""
    from bll.formats.custom_form import fill_blank_form, label_of, read_blank_form

    plan = DocPlan(kind="custom", layout_key=CUSTOM_LAYOUT, title="其他（自己放的版式）")
    if not template:
        plan.note = "选了「其他」，但还没把当版式的那份空白表放进框里。"
        return plan
    blank = read_blank_form(template)
    plan.blank = blank
    if not blank.ok:
        plan.note = blank.why
        return plan
    plan.title = f"其他（按「{blank.name}」）"
    content = read_contents(_paths_of(src), notes=notes, drawing_dims=True, should_stop=should_stop)
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}")
    got = fill_blank_form(content, blank, cfg=cfg, should_stop=should_stop, order_no=order_no,
                          kind=template_kind)
    plan.form = got
    plan.flags = list(got.flags)
    if blank.truncated:
        plan.flags.append(blank.truncated)
    if not got.ok:
        plan.note = got.note or "没按这张表填出任何一格。"
        return plan
    # 缺漏确认（2026-11-13 与转 excel-合同同形）：跑两遍不一样 / 只有一遍填了的格子先问
    # （两遍的值摆成下拉）；表上标签右边空着、模型没填出来的格子再问。铁律 3：不替人挑一个印上去
    filled = {ref for ref, _v in got.cells}
    asked: set = set()
    for ref, a, b in ((getattr(got, "twice", None) or {}).get("cells") or []):
        plan.asks.append((ref, label_of(blank, ref) or ref, ""))
        plan.choices[ref] = [v for v in (a, b) if str(v).strip()]
        asked.add(ref)
    for ref, label in blank.slots:
        if ref not in filled and ref not in asked:
            plan.asks.append((ref, f"{str(label).rstrip('：:')}：＿＿", ""))
            asked.add(ref)
    plan.ok = True
    return plan


#: 订货明细跑两遍时、两遍不一样的格子交给缺漏确认窗的键：「twice:第几行:第几列」（行、列都从 0 数）
_TWICE_ROW = "twice:"


def _second_table(content, cfg, layout, should_stop):
    """订货明细的第二遍（2026-11-13）：按先后试第二个模型（`twice.second_models`，同填表那一遍的口径），
    都没成就照第一遍的模型再整理一遍——没得比比慢一点糟。整份 PDF 直发那一支照第一遍的模型
    （kimi 不收 file 段）。回 (表, (实际用的模型, 第二个模型没成的原因))。"""
    from bll.formats import twice
    from bll.formats.ai_convert import to_table

    if getattr(content, "raw_pdf", None) is not None:
        models: list = []           # 整份 PDF 直发那一支照第一遍的模型（kimi 不收 file 段）
    else:
        # 有字走 text 段、只有图走 vision 段（同 `twice.second_models` 的口径）
        models = twice.second_models(cfg, vision=not str(getattr(content, "text", "") or "").strip())
    whys: list[str] = []
    for model in models:
        table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop, model=model)
        if table.ok or (should_stop is not None and should_stop()):
            return table, (model, "；".join(whys))
        whys.append(f"{model}：{table.note or '没整理出表。'}")
        twice.mark_unavailable(model, table.note or "")
    table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop)
    return table, ("", "；".join(whys))


def _plan_table(src, *, cfg: dict | None, progress, should_stop,
                notes: str | None = None) -> DocPlan:
    """订货明细（2026-11-13 用户「让别的转 excel 与转 excel-合同的工作流一致」）：跑两遍、逐格比一比，
    两遍不一样的格子清空、摆成下拉交给缺漏确认窗问人（铁律 3：不替人挑一个印上去）；
    行数对不上 / 第二遍没成就不比、照第一遍。"""
    from bll.formats import twice as twice_mod
    from bll.formats.ai_convert import needs_transcribe, to_table, transcribe_first
    from bll.formats.content import recap
    from bll.formats.excel_layouts import load_layout

    layout_key = "detail"
    plan = DocPlan(kind="table", layout_key=layout_key, title=layout_title(layout_key))
    layout = load_layout(layout_key)
    content = read_contents(_paths_of(src), notes=notes, drawing_dims=True, should_stop=should_stop)
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}")
    twice_on = twice_mod.enabled_for(layout_key, cfg)
    content_b = None
    if needs_transcribe(content):
        # 图片、扫描件两遍各抄一份字（同合同那条：两遍共用一份抄错的字就比不出来）
        if twice_on:
            from bll.formats.ai_form import _transcribe_both

            content, content_b = _transcribe_both(content, cfg=cfg, progress=progress,
                                                  should_stop=should_stop)
        else:
            content, _said = transcribe_first(content, cfg=cfg, should_stop=should_stop,
                                              progress=(lambda n: progress(n))
                                              if progress is not None else None)
    content = recap(content)
    if content_b is not None:
        content_b = recap(content_b) if str(getattr(content_b, "text", "") or "").strip() else None

    table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop)
    plan.table = table
    plan.content = content
    plan.source_label = _src_label(src, notes)
    plan.stem = _src_stem(src, notes) if _has_notes(notes) else ""
    if not table.ok:
        plan.note = table.note or "没整理出表。"
        return plan
    plan.flags = list(table.flags)
    if twice_on:
        second, _used = _second_table(content_b or content, cfg, layout, should_stop)
        if not second.ok:
            plan.flags.append("第二遍没整理出表：" + (second.note or "没交回表。"))
        else:
            # 两遍行数一样照行号配；不一样按编号（没有编号那一列就按整行）对齐，对不上的行确认窗里问「列上 / 不列」
            # （2026-12-04 用户「所有对不上的不确定的都要问人」——原先行数不一样就不比、照第一遍出）
            pairs, only_a, only_b = _table_row_pairs(table.rows, second.rows, layout)
            differ: list[tuple[int, int, str, str]] = []
            for i, i_b in pairs:
                row_a, row_b = table.rows[i], second.rows[i_b]
                for j in range(max(len(row_a), len(row_b))):
                    a = (str(row_a[j]).strip() if j < len(row_a) else "")
                    b = (str(row_b[j]).strip() if j < len(row_b) else "")
                    if a != b:
                        differ.append((i, j, a, b))
            for i, j, a, b in differ:
                if j < len(table.rows[i]):
                    table.rows[i][j] = ""
                head = (table.headers[j] if j < len(table.headers) and str(table.headers[j]).strip()
                        else f"第 {j + 1} 列")
                key = f"{_TWICE_ROW}{i}:{j}"
                plan.asks.append((key, f"第 {i + 1} 行 · {head}", ""))
                plan.choices[key] = [v for v in (a, b) if v]
            _table_row_asks(plan, table, second, only_a, only_b, layout)
    _table_area_asks(plan, table, layout)
    plan.ok = True
    return plan


def _table_row_pairs(rows_a: list, rows_b: list, layout) -> tuple[list, list, list]:
    """订货明细两遍的行怎么配：行数一样照行号（原来的口径，一字不改）；不一样按编号对齐（`difflib`，没有编号那一列按整行），
    一段对一段、长短一样的照先后配上，别的算只在一遍有。回 ([(第一遍行号, 第二遍行号)], 只在第一遍的行号, 只在第二遍的行号)。"""
    import difflib

    if len(rows_a) == len(rows_b):
        return [(i, i) for i in range(len(rows_a))], [], []
    roles = list(getattr(layout, "roles", None) or [])
    at = roles.index("glass_no") if "glass_no" in roles else -1

    def key(row) -> str:
        cells = [str(c or "").strip() for c in row]
        return cells[at] if 0 <= at < len(cells) and cells[at] else "\t".join(cells)

    pairs, only_a, only_b = [], [], []
    matcher = difflib.SequenceMatcher(a=[key(r) for r in rows_a], b=[key(r) for r in rows_b], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            pairs.extend(zip(range(i1, i2), range(j1, j2)))
        else:
            only_a.extend(range(i1, i2))
            only_b.extend(range(j1, j2))
    return pairs, only_a, only_b


def _table_row_asks(plan: DocPlan, table, second, only_a: list, only_b: list, layout) -> None:
    """订货明细两遍里只在一遍有的行：「第 N 行（编号 …）这一行」问「列上 / 不列」、一个都不预选；人留空照原样
    （第一遍有的照印、第二遍有的不加）。落文件时 `_render_table` 照答的去掉 / 加上。"""
    from bll.formats.twice import ROW_KEEP, ROW_SKIP

    roles = list(getattr(layout, "roles", None) or [])

    def label(row, where: str) -> str:
        cell = {r: (str(row[k]).strip() if k < len(row) and row[k] is not None else "") for k, r in enumerate(roles)}
        size = "×".join(x for x in (cell.get("height", ""), cell.get("width", "")) if x)
        bits = "，".join(x for x in (cell.get("glass_no", ""), size, f"{cell['qty']} 片" if cell.get("qty") else "") if x)
        return f"{where}（{bits}）这一行" if bits else f"{where}这一行"

    for i in only_a:
        key = f"{_TWICE_ROW}drop:{i}"
        plan.asks.append((key, label(table.rows[i], f"第 {i + 1} 行"), ""))
        plan.choices[key] = [ROW_KEEP, ROW_SKIP]
    for j in only_b:
        key = f"{_TWICE_ROW}add:{len(plan.add_rows)}"
        plan.add_rows.append(list(second.rows[j]))
        plan.asks.append((key, label(second.rows[j], f"第二遍第 {j + 1} 行"), ""))
        plan.choices[key] = [ROW_KEEP, ROW_SKIP]
    if only_a or only_b:
        plan.flags.append(f"两遍行数不一样（{len(table.rows)} 行对 {len(second.rows)} 行），"
                          f"{len(only_a) + len(only_b)} 行只有一遍读出来。")


def _table_area_asks(plan: DocPlan, table, layout) -> None:
    """订货明细一行写的面积和宽 × 高 × 数量对不上（`price_fill.area_agrees`，2026-12-03 用户「所有对不上的不确定的都要问人」）：
    那一行面积、金额空着，确认窗里问「第 N 行 · 面积」、下拉里摆原件写的与算出来的两个数；落文件时照人挑的写回去、金额跟着算
    （`_render_table`）。两遍不一样、那一格已经在问的不再问；宽高数量缺一样没得比的不问。"""
    from bll.formats import price_fill
    from bll.numfmt import fmt_num

    col = {role: i for i, role in enumerate(getattr(layout, "roles", None) or [])}
    if not {"height", "width", "qty", "area"} <= set(col):
        return
    asked = {k for k, _label, _v in plan.asks}
    said: list[str] = []
    for i, row in enumerate(table.rows or []):
        def cell(role, row=row):
            j = col.get(role)
            return str(row[j]).strip() if j is not None and j < len(row) and row[j] is not None else ""

        key = f"{_TWICE_ROW}{i}:{col['area']}"
        dims = (cell("height"), cell("width"), cell("qty"))
        if key in asked or col["area"] >= len(row) or price_fill.area_agrees(cell("area"), *dims) is not False:
            continue
        shown, calc = cell("area"), fmt_num(price_fill.piece_area(*dims), price_fill.AREA_PLACES)
        amount_col = col.get("amount")
        plan.area_rows[i] = {"area": col["area"], "amount": amount_col, "shown": shown,
                             "amount0": cell("amount"), "price": cell("unit_price"), "dims": dims}
        row[col["area"]] = ""
        if amount_col is not None and amount_col < len(row):
            row[amount_col] = ""
        head = (table.headers[col["area"]] if col["area"] < len(table.headers or [])
                and str(table.headers[col["area"]]).strip() else "面积")
        plan.asks.append((key, f"第 {i + 1} 行 · {head}", ""))
        plan.choices[key] = [f"{shown}（原件写的）", f"{calc}（宽×高×数量）"]
        said.append(f"第 {i + 1} 行（原件写 {shown}，宽×高×数量是 {calc}）")
    if said:
        plan.flags.append("面积和宽×高×数量对不上，空着：" + "、".join(said) + "。")


def render_plan(plan: DocPlan, *, conn: sqlite3.Connection | None = None,
                out_path: str | Path | None = None,
                filled: dict | None = None, outsource: dict | None = None) -> tuple[str, str]:
    """把 `plan_doc_with_layout` 的结果落成文件。`filled` 是人在确认窗里补的那几格。
    `outsource`：外协单那一条人在确认窗里定的（勾的行、外协厂家、单价…，2026-11-23）；别的版式不看它。

    **人补的值优先**（铁律 2：数字不由 LLM 静默落地——人明确写进去的那一份才作数）。
    回的那一句只说结果（2026-10-15）：flags、按了几条规则、哪几格是手填的都不拼上去。
    """
    if not plan.ok:
        return "", plan.note or "没填出这份单据。"
    if plan.kind == "custom":
        return _render_custom(plan, conn=conn, out_path=out_path, filled=filled)
    if plan.kind == "table":
        return _render_table(plan, conn=conn, out_path=out_path, filled=filled)
    if plan.kind == "outsource":
        return _render_outsource(plan, conn=conn, out_path=out_path, filled=filled, outsource=outsource)
    if plan.kind == "quote":
        return _render_quote(plan, conn=conn, out_path=out_path, filled=filled)
    if plan.kind == "wl_price":
        # 价格确认书草案不登记进库（同明言AI 的 `wl_price_draft`，2026-12-12 复核）
        from bll.formats import wl_price_doc as wl

        return wl.render(plan.form, conn=conn, out_path=out_path, filled=filled)

    import importlib

    form = plan.form
    values = dict(getattr(form, "values", {}) or {})
    data = dict(getattr(form, "data", {}) or {})
    if filled:
        got = {k: str(v).strip() for k, v in filled.items() if str(v or "").strip()}
        from bll.formats.ai_form import CONFIG_ASK, EXTRA_ASK, FRAME_ASK
        from bll.formats.twice import TWICE_ASK

        # 两遍不一样的那几格、副框米数（2026-10-27）、产品名称（2026-11-01）、附加计费的数量（2026-11-05）：都要整个 `_build` 重跑
        rebuilt = (TWICE_ASK, CONFIG_ASK, EXTRA_ASK)
        both = {k: v for k, v in got.items() if k.startswith(rebuilt) or k == FRAME_ASK}
        if both:
            # 两遍不一样的那几格人答了（2026-10-23）：写进填表那一份、整个 `_build` 重跑（面积金额合计跟着重算）
            from bll.formats.ai_form import rebuild

            again = rebuild(form, both)
            if again is not None:
                values, data = dict(again[0]), dict(again[1])
        got = {k: v for k, v in got.items() if not k.startswith(rebuilt) and k != FRAME_ASK}
        if got:
            # 并进来之后程序那几道确定性的处理再跑一遍（日期写法、中空默认交期，2026-10-06）
            from bll.formats.ai_form import apply_answers

            values, data, _answered = apply_answers(values, data, got)
    for key, value in (getattr(plan, "fixed", None) or {}).items():
        # 程序从原件里定下的那几样（大合同说明第 1 条，2026-11-01）：人在确认窗里答了的照人答的
        if not str(values.get(key) or "").strip():
            values[key] = value
    # 真印出去的那一份挂回 plan（给「录入 ERP…」存待录入单，2026-11-02）；渲染件拿的是另一份拷贝，改不到它
    plan.final_values, plan.final_data = dict(values), dict(data)

    try:
        # 这家公司换过 / 新建的格式由通用填写器照公司那一份模板填（2026-12-03）；取不到模板文件当场停下说原因
        render = company_renderer(plan.layout_key)
    except ValueError as exc:
        _drop_bubbles(plan)
        return "", errtext.said(exc)
    if render is None:
        where = _SHEET_RENDERERS.get(plan.layout_key)
        mod = importlib.import_module(where[0])
        render = getattr(mod, where[1])
    try:
        # `allow_empty=True`：格式页这条路是「从一份文件里读出多少算多少」，
        # 读不出逐片明细也要出一份表体空着的单据（2026-09-18 用户「不要直接不出了」）。
        # 接单页那条路不传它，没有明细照旧当场拦住。
        out, _missing, note = render(data, values, out_path=out_path, allow_empty=True)
    except PermissionError as exc:
        _drop_bubbles(plan)
        return "", errtext.said(exc)
    except (ValueError, OSError) as exc:
        _drop_bubbles(plan)
        return "", errtext.said(exc)
    _register(conn, out)
    said = f"已按《{plan.title}》的版式出好：{note}"
    tail = _attach_bubbles(plan, out, conn)
    if tail:
        said = said.rstrip() + ("" if said.rstrip().endswith("。") else "。") + tail
    return str(out), said


def _render_custom(plan: DocPlan, *, conn, out_path, filled: dict | None) -> tuple[str, str]:
    """「其他」：把填好的格子写进那张空白表的副本。`filled` 的 key 就是格子号（A1 这样）。"""
    from bll.exports import export_root
    from bll.formats.custom_form import render_blank_form

    blank, got = plan.blank, plan.form
    cells = list(got.cells)
    if filled:
        by_ref = {str(k).strip().upper(): str(v).strip() for k, v in filled.items()
                  if str(v or "").strip()}
        if by_ref:
            cells = [(ref, by_ref.pop(ref, value)) for ref, value in cells]
            cells.extend(by_ref.items())
    if out_path is None:
        out_path = Path(export_root()) / f"{Path(blank.name).stem}-已填-{clock.stamp()}.xlsx"
    try:
        out, notes = render_blank_form(blank, cells, out_path)
    except (OSError, ValueError) as exc:
        return "", f"写不出这份表：{errtext.said(exc)}"
    _register(conn, out)
    # 只说填了几格（`render_blank_form` 最后一句恒是它）；拒填了哪几格、flags 不拼上去（2026-10-15）
    return str(out), f"已按你放进来的《{blank.name}》{notes[-1] if notes else '填好了。'}"


def _table_row_answers(table, add_rows: list, filled: dict) -> None:
    """订货明细只在一遍有的那几行（`_table_row_asks`）照人答的：第一遍有的选「不列」去掉，第二遍有的选「列上」加在最后。
    跑在逐格答案、面积那几问写回之后（那几样按第一遍的行号认）；留空照原样。"""
    from bll.formats.twice import ROW_KEEP, ROW_SKIP

    drop, add = set(), []
    for key, value in filled.items():
        text = str(value or "").strip()
        if not text or not str(key).startswith(_TWICE_ROW):
            continue
        kind, _, n = str(key)[len(_TWICE_ROW):].partition(":")
        if not n.isdigit():
            continue
        if kind == "drop" and text.startswith(ROW_SKIP[0]):
            drop.add(int(n))
        elif kind == "add" and text.startswith(ROW_KEEP[0]) and int(n) < len(add_rows):
            add.append(list(add_rows[int(n)]))
    if drop or add:
        table.rows = [row for i, row in enumerate(table.rows) if i not in drop] + add


def _table_area_answers(table, area_rows: dict, area_keys: dict, filled: dict) -> None:
    """订货明细面积那几问（`_table_area_asks`）人挑 / 写的数写回那一行，金额跟着算：挑的就是原件写的那个，原件写的金额照留；
    挑了另一个，金额 = 面积 × 单价（`price_fill.amount_of`，宽高数量都在时乘没取整的）。人留空的照旧空着。"""
    import re

    from bll.formats import price_fill
    from bll.numfmt import fmt_num, parse_num

    for key, i in area_keys.items():
        m = re.search(r"\d+(?:\.\d+)?", str(filled.get(key) or ""))
        got = parse_num(m.group(0)) if m else None
        meta = area_rows.get(i) or {}
        if got is None or not 0 <= i < len(table.rows):
            continue
        row = table.rows[i]
        row[meta["area"]] = fmt_num(got, price_fill.AREA_PLACES)
        amount_col = meta.get("amount")
        if amount_col is None or amount_col >= len(row):
            continue
        if parse_num(meta.get("shown")) == got and str(meta.get("amount0") or "").strip():
            row[amount_col] = meta["amount0"]
            continue
        amount, _raw = price_fill.amount_of(got, meta.get("price"), *(meta.get("dims") or (None, None, None)))
        if amount is not None:
            row[amount_col] = fmt_num(amount, price_fill.MONEY_PLACES)


def _render_table(plan: DocPlan, *, conn, out_path, filled: dict | None) -> tuple[str, str]:
    """订货明细（2026-11-13）：两遍不一样、在确认窗里补过的那几格写回表里，再照原来那条路落文件。
    `filled` 的键是「twice:第几行:第几列」。"""
    from bll.exports import doc_file_name

    table = plan.table
    table.rows = [list(r) for r in (table.rows or [])]
    area_keys = {f"{_TWICE_ROW}{i}:{meta['area']}": i for i, meta in (plan.area_rows or {}).items()}
    if filled:
        for key, value in filled.items():
            value = str(value).strip()
            if not value or not str(key).startswith(_TWICE_ROW) or key in area_keys:
                continue
            parts = str(key)[len(_TWICE_ROW):].split(":", 1)
            try:
                i, j = int(parts[0]), int(parts[1])
            except (ValueError, IndexError):
                continue
            if 0 <= i < len(table.rows) and 0 <= j < len(table.rows[i]):
                table.rows[i][j] = value
    _table_area_answers(table, plan.area_rows or {}, area_keys, filled or {})
    _table_row_answers(table, plan.add_rows or [], filled or {})
    if out_path is None:
        out_path = doc_file_name("订货明细",
                                 _column_value(table, ("客户名称", "客户", "需方")),
                                 _column_value(table, ("项目名称", "工程名称", "项目")),
                                 suffix=".xlsx",
                                 fallback=plan.stem or Path(plan.source_label).stem)
    return export_table(table, fmt="xlsx", source_name=plan.source_label, conn=conn,
                        out_path=out_path, content=plan.content, stem=plan.stem)


def export_doc_with_layout(src: str | Path, *, layout_key: str,
                           conn: sqlite3.Connection | None = None,
                           cfg: dict | None = None, out_path: str | Path | None = None,
                           progress: Callable[[str], None] | None = None,
                           should_stop=None, notes: str | None = None, order_no: str = "",
                           **_ignored) -> tuple[str, str]:
    """一份文件 → 厂里那种单据（**真模板，不是一张光秃秃的表**）。

    `order_no`（2026-10-23）：这份单据是给哪一单开的那一单的订单号，印进「合同号」那一格（见 `plan_doc_with_layout`）。

    2026-09-16 用户：「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来，
    模块理解不了内容。」在此之前选了版式也只是把模板的 7 个表头文字塞进提示词，
    落文件走的仍是通用两页工作簿——抬头、合同号、提货方式、加工要求、合计、条款、落款全没有，
    而且**选版式比不选还差**（钉死的 7 列里放不下玻璃配置，产品名称分组行被整段丢掉）。

    现在：qwen 把原文填成一份表单（`bll/formats/ai_form`），再交给接单页那条路**同一份**
    渲染代码（`render_contract_sheet` / `render_order_sheet`）。版式、算术、打勾、缺项如实报
    都归模块（铁律 1）。

    2026-09-20 起这个函数**只是把 `plan_doc_with_layout` + `render_plan` 串起来**
    （界面那条路要在两者中间弹一次确认窗，见 DocPlan）。**别再往这儿加逻辑**——
    加在这里界面那条路就读不到，两条路出来的单据会不一样，正是本仓反复记的
    「同一份文件两个答案」。不弹窗的调用方（用例、AI 工具）行为逐字不变。

    回的那一句只说结果（2026-10-15 用户：界面上不留提醒）——原先这里把合计对不上、几格空着这些
    提示一句不截地接在后面（2026-09-16 对抗式复核），现在那几句只在 `plan.flags` 里。
    """
    if not is_doc_layout(layout_key) and layout_key != CUSTOM_LAYOUT:
        # 「订货明细」那种没有独立文书，仍走通用表
        return export_content_as(src, fmt="xlsx", conn=conn, cfg=cfg, out_path=out_path,
                                 layout_key=layout_key, progress=progress,
                                 should_stop=should_stop, notes=notes)
    plan = plan_doc_with_layout(src, layout_key=layout_key, cfg=cfg, progress=progress,
                                should_stop=should_stop, notes=notes, order_no=order_no, **_ignored)
    # 不弹确认窗的这条（对话、用例）：空着的格按「我的记忆」里的常用值补，结果里点名（2026-10-06）
    return render_plan(plan, conn=conn, out_path=out_path,
                       filled=_auto_filled(plan))


def export_docs_with_layout(src, *, layout_key: str, conn: sqlite3.Connection | None = None,
                            cfg: dict | None = None, out_path: str | Path | None = None,
                            progress: Callable[[str], None] | None = None,
                            should_stop=None, notes: str | None = None, order_no: str = "",
                            **_ignored) -> list[tuple[str, str]]:
    """同 `export_doc_with_layout`，几份委外单一起放进来时一份委外单出一份（2026-10-16，`plan_docs_with_layout`）。
    回 [(产物路径, 一句话)]；只有一份时与 `export_doc_with_layout` 一样（`out_path` 只对那一份有用）。
    `order_no`：同 `export_doc_with_layout`（几份委外单分开出时一份都不印，见 `plan_docs_with_layout`）。"""
    if not is_doc_layout(layout_key):
        return [export_doc_with_layout(src, layout_key=layout_key, conn=conn, cfg=cfg, out_path=out_path,
                                       progress=progress, should_stop=should_stop, notes=notes,
                                       order_no=order_no, **_ignored)]
    plans = plan_docs_with_layout(src, layout_key=layout_key, cfg=cfg, progress=progress,
                                  should_stop=should_stop, notes=notes, order_no=order_no, **_ignored)
    if len(plans) == 1:
        return [render_plan(plans[0], conn=conn, out_path=out_path,
                            filled=_auto_filled(plans[0]))]
    return [render_plan(plan, conn=conn, filled=_auto_filled(plan)) for plan in plans]



def _auto_filled(plan: DocPlan) -> dict | None:
    """不弹确认窗的那条路（对话、用例）落单据时替人填的：程序规则「合同上的格子没写时」的本厂写法（2026-11-01）
    与「我的记忆」里的常用值（2026-10-06，后者优先）。"""
    return {**dict(getattr(plan, "defaults", None) or {}), **dict(plan.remembered or {})} or None


#: 版式 key → 中文名（说话用）
_LAYOUT_ZH = {"contract": "加工承揽合同（附明细表）",
              "contract_flat": "加工承揽合同（不附明细）",
              "order": "订单", "detail": "订货明细",
              "statement": "对账单（带序号）", "statement_plain": "对账单（不带序号）",
              "big_contract": "工程玻璃定作加工合同（大合同）", OUTSOURCE_LAYOUT: "外协单",
              QUOTE_LAYOUT: "报价单", QUOTE_WORD_LAYOUT: "报价单", WL_PRICE_LAYOUT: "价格确认书（联动调价）"}


def export_content_as(src: str | Path, *, fmt: str = "xlsx",
                      conn: sqlite3.Connection | None = None,
                      cfg: dict | None = None, out_path: str | Path | None = None,
                      layout_key: str = "",
                      progress: Callable[[str], None] | None = None,
                      should_stop=None, notes: str | None = None,
                      **_ignored) -> tuple[str, str]:
    """把文件内容整理成一张表 → xlsx / pdf / docx。

    `layout_key`：用户在第二个下拉里选的厂里单据版式（空 = 不指定，qwen 自己看着整理）。
    2026-09-16 用户「excel 转 pdf 的时候也需要可以选择导出的格式」——所以版式对三种产物都管用，
    不只 Excel。

    **不指定那条走 `to_document`，不是平表**（2026-09-16 用户「这次是文字一点都没提取出来」）：
    平表 {headers, rows} 里没有加工要求、合同号、需方的位置，模型于是一个都不给。
    钉死了版式的那条仍走 `to_table`——那边列结构是版式说了算，不该由模型另开一套。

    `notes`：整理页那段「临时信息」（2026-10-05），并进原文当最后一份；`src` 可以是空的
    （只有临时信息），产物就叫「临时信息_整理_…」。不给 = 老行为，文件名与来源一个字不变。
    """
    if fmt == "xlsx" and layout_key == "detail":
        # 订货明细 + 一份带「原始表」的工作簿：整理好的明细写进同一个工作簿的「最终表」（2026-10-21，
        # `bll/formats/final_sheet`）。判据只在 `final_sheet.detect`，整理页与对话里的 convert_file 都走到这里
        from bll.formats import final_sheet

        plan = final_sheet.detect_single(src)
        if plan is not None:
            return final_sheet.export_detail_workbook(src, conn=conn, cfg=cfg, out_path=out_path,
                                                      progress=progress, should_stop=should_stop,
                                                      notes=notes, plan=plan)
    label = _src_label(src, notes)
    # 文件名那一截只在有临时信息时另给（老行为是从「来源」那句里取，不动它）
    stem = _src_stem(src, notes) if _has_notes(notes) else ""
    if not layout_key:
        content = read_contents(_paths_of(src), notes=notes, drawing_dims=True, should_stop=should_stop)
        if progress is not None:
            progress(f"已读出文件内容：{content.note or ''}")
        doc = to_document(content, cfg=cfg, should_stop=should_stop)
        if not doc.ok:
            # **整理没成也要出一份半成品**（2026-09-18 用户「不要直接不出了」）：
            # 文件里读到的原文与表原样摆进去，缺的格子空着，说明里写清是半成品。
            doc = _salvage_doc(content, doc.note or "没整理出内容。")
            if doc is None:
                return "", (content.note or "这份文件里一个字都没读出来，没东西可转。")
        return export_doc(doc, fmt=fmt, source_name=label, conn=conn,
                          out_path=out_path, content=content, stem=stem)
    content, table, err = _organize(src, cfg, layout_key, progress, should_stop,
                                    notes=notes)
    if err:
        doc = _salvage_doc(content, err)
        if doc is None:
            return "", err
        return export_doc(doc, fmt=fmt, source_name=label, conn=conn,
                          out_path=out_path, content=content, stem=stem)
    if layout_key == "detail" and out_path is None:
        # 订货明细缺省的产物名同合同、订单：日期 + 客户 + 项目 + 「订货明细」（`exports.doc_file_name`，2026-11-05 用户：
        # 「所有适用于合同的规则都适用于大合同、订单、订货明细」）；表里没有客户、项目那两列时中间写来源文件名
        from bll.exports import doc_file_name

        out_path = doc_file_name("订货明细", _column_value(table, ("客户名称", "客户", "需方")),
                                 _column_value(table, ("项目名称", "工程名称", "项目")), suffix=f".{fmt}",
                                 fallback=stem or Path(label).stem)
    return export_table(table, fmt=fmt, source_name=label, conn=conn,
                        out_path=out_path, content=content, stem=stem)


def _column_value(table, names: tuple[str, ...]) -> str:
    """表里叫这几个名字之一的那一列第一个不空的格（订货明细起文件名用）；没有这一列回空串。"""
    headers = [str(h or "").strip() for h in getattr(table, "headers", None) or []]
    for name in names:
        if name in headers:
            i = headers.index(name)
            for row in getattr(table, "rows", None) or []:
                if i < len(row) and str(row[i] or "").strip():
                    return str(row[i]).strip()
    return ""


def _organize(src, cfg, layout_key: str, progress, should_stop=None,
              notes: str | None = None):
    """三条「整理成一张表」的出口共用的前半段：读内容 → qwen 整理（可带版式）。

    返回 (content, table, 出错时的中文说明)。`notes` = 整理页那段临时信息（2026-10-05）。
    """
    content = read_contents(_paths_of(src), notes=notes, drawing_dims=True, should_stop=should_stop)
    layout = load_layout(layout_key) if layout_key else None
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}")
    table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop)
    if not table.ok:
        return content, table, (table.note or "没整理出表。")
    return content, table, ""


def _note_lines(table: AiTable, content: Content, source_name: str) -> list[str]:
    """产物「说明」页那几句。三种产物共用一份，免得三处说法不一致。
    2026-10-15 起不写模型怎么干的活（「数字回查只查了…」「没有经过模型」删了）。"""
    lines = [f"来源：{source_name}", f"这份文件是：{content.zh}"]
    lines.extend(_method_note_lines(table.method, table.note))
    lines.extend(table.flags)
    return lines


def _method_note_lines(method: str, note: str) -> list[str]:
    """「整理方式」「说明」两行，空的那一行不印（源头那边把讲模型的说法删空了时，别留一行「说明：」）。"""
    out = []
    if str(method or "").strip():
        out.append(f"整理方式：{method}")
    if str(note or "").strip():
        out.append(f"说明：{note}")
    return out


#: 三种产物的写法（转 Excel / 转 PDF / 转 Word 共用同一份表，只是落成不同文件）
TABLE_FORMATS = {"xlsx": "Excel", "pdf": "PDF", "docx": "Word"}


def export_table(table: AiTable, *, fmt: str, source_name: str,
                 conn: sqlite3.Connection | None = None,
                 out_path: str | Path | None = None,
                 content: Content | None = None,
                 extra_notes: list[str] | None = None,
                 stem: str = "") -> tuple[str, str]:
    """一张已经整理好的表 → xlsx / pdf / docx。三条出口共用，免得三处写法各走各的。

    `extra_notes`：接在说明后面逐条印的内容（PDF / Word 版的字段与成段文字走这里；
    Excel 版自己有「信息」「文字」两页，不走这条）。
    `stem`：产物文件名那一截。不给就照老样子从 `source_name` 里取（2026-10-05 起只有带着
    临时信息时调用方才给——「X；另有临时信息」这种来源取不出像样的文件名）。
    """
    if fmt not in TABLE_FORMATS:
        return "", f"还不会出「{fmt}」这种格式。"
    if not table.ok or not table.headers:
        return "", table.note or "没有可写的表。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = stem or Path(source_name).stem or "转换"
    out = Path(out_path) if out_path else folder / f"{stem}_整理_{clock.stamp()}.{fmt}"
    notes = (_note_lines(table, content, source_name) if content is not None
             else [f"来源：{source_name}", *_method_note_lines(table.method, table.note),
                   *table.flags])
    notes = list(notes) + list(extra_notes or [])
    if fmt == "xlsx":
        path = write_table_xlsx(table, out, source_name=source_name, content=content)
        if not path:
            return "", "表写不进导出目录。"
    elif fmt == "pdf":
        from bll.formats.pdf_cn import render_table_pdf

        path, said = render_table_pdf(out, title=f"{stem}（{table.method}）" if table.method else stem,
                                      headers=table.headers, rows=table.rows, footers=notes)
        if not path:
            return "", said
    else:
        try:
            from docx import Document
        except ImportError:
            return "", "没有安装 python-docx，出不了 Word；Excel / PDF / DXF 不受影响。"
        doc = Document()
        doc.add_heading(stem, level=1)
        t = doc.add_table(rows=1, cols=max(len(table.headers), 1))
        for i, head in enumerate(table.headers):
            t.rows[0].cells[i].text = head
        for row in table.rows:
            cells = t.add_row().cells
            for i, value in enumerate(row):
                cells[i].text = value
        for line in notes:
            doc.add_paragraph(line)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            doc.save(str(out))
        except OSError as exc:
            return "", f"Word 写不出去：{errtext.said(exc)}"
        path = str(out)
    _register(conn, path)
    return str(path), (f"已整理成 {TABLE_FORMATS[fmt]}：{len(table.rows)} 行 {len(table.headers)} 列，"
                       f"出到 {Path(path).name}。")


def export_doc(doc: AiDoc, *, fmt: str, source_name: str,
               conn: sqlite3.Connection | None = None,
               out_path: str | Path | None = None,
               content: Content | None = None,
               stem: str = "") -> tuple[str, str]:
    """`AiDoc`（字段 + 表 + 成段文字）→ xlsx / pdf / docx。

    Excel 版分页摆：信息 / 内容（行最多的那张表）/ 其余的表各一页 / 文字 / 说明。
    PDF 与 Word 只有一条正文，所以主表照摆、字段与成段文字接在表后面逐条印——
    **一条都不许省**（用户要的就是加工要求这类文字，掉在这一步等于没抽）。
    """
    if fmt != "txt" and fmt not in TABLE_FORMATS:
        return "", f"还不会出「{fmt}」这种格式。"
    if not doc.ok:
        return "", doc.note or "没读出内容。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = stem or Path(source_name).stem or "转换"     # `stem` 的口径同 `export_table`
    out = Path(out_path) if out_path else folder / f"{stem}_整理_{clock.stamp()}.{fmt}"

    if fmt == "txt":
        # 「提取文字 → 整理成文字」（2026-09-22）：字段、每张表、成段文字全摆进一份 txt，
        # 表格用竖线排成行；末尾接「说明」（怎么来的、要不要核）。一条都不省。
        lines = [f"【{doc.doc_type or '整理结果'}】来源：{source_name}", ""]
        if doc.fields:
            lines.append("【信息】")
            lines.extend(f"{name}：{value}" for name, value in doc.fields)
            lines.append("")
        for title, heads, rows in doc.tables:
            lines.append(f"【表：{title}】（{len(rows)} 行）")
            lines.append(" | ".join(heads))
            lines.extend(" | ".join(str(c) for c in r) for r in rows)
            lines.append("")
        for title, body in doc.texts:
            lines.append(f"【{title}】")
            lines.append(body)
            lines.append("")
        lines.append("【说明】")
        lines.extend(_doc_note_lines(doc, content, source_name))
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")   # 记事本直接打开不乱码
        except OSError:
            return "", "文件写不进导出目录。"
        _register(conn, out)
        if doc.doc_type == SALVAGE_TYPE:
            return str(out), _salvage_said(doc, out.name)
        counted = sum(len(rows) for _t, _h, rows in doc.tables)
        return str(out), (f"已整理成文字：{len(doc.fields)} 个字段、{len(doc.tables)} 张表（共 {counted} 行）、"
                          f"{len(doc.texts)} 段文字，出到 {out.name}。")

    if fmt != "xlsx":
        main = doc.main_table
        if main is not None:
            _title, headers, rows = main
        else:
            # 一张表都没有（纯文字单据）：把字段摆成两列，正文接在后面
            headers, rows = ["项目", "内容"], [[k, v] for k, v in doc.fields]
        table = AiTable(headers=headers, rows=rows, ok=bool(headers and rows),
                        needs_review=doc.needs_review, method=doc.method,
                        note=doc.note, flags=list(doc.flags))
        if not table.ok:
            return "", doc.note or "没有可写的内容。"
        path, said = export_table(table, fmt=fmt, source_name=source_name, conn=conn,
                                  out_path=out_path, content=content,
                                  extra_notes=_doc_body_lines(doc, skip_main=main is not None),
                                  stem=stem)
        if path and doc.doc_type == SALVAGE_TYPE:
            said = _salvage_said(doc, Path(path).name)
        return path, said

    path = write_doc_xlsx(doc, out, source_name=source_name, content=content)
    if not path:
        return "", "文件写不进导出目录。"
    _register(conn, path)
    if doc.doc_type == SALVAGE_TYPE:
        return str(path), _salvage_said(doc, Path(path).name)
    counted = sum(len(rows) for _t, _h, rows in doc.tables)
    return str(path), (f"已整理成 Excel：{len(doc.fields)} 个字段、{len(doc.tables)} 张表（共 {counted} 行）、"
                       f"{len(doc.texts)} 段文字，出到 {Path(path).name}。")


def _doc_body_lines(doc: AiDoc, *, skip_main: bool) -> list[str]:
    """PDF / Word 版里接在表后面的那几段：字段、其余的表、成段文字。"""
    lines: list[str] = []
    if doc.fields:
        lines.append("这份单据上的信息：")
        lines.extend(f"{name}：{value}" for name, value in doc.fields)
    main = doc.main_table
    for title, heads, rows in doc.tables:
        if skip_main and main is not None and (title, heads, rows) == main:
            continue
        lines.append(f"另一张表《{title}》：")
        lines.append(" | ".join(heads))
        lines.extend(" | ".join(r) for r in rows)
    for title, body in doc.texts:
        lines.append(f"{title}：")
        lines.append(body)
    return lines


def _doc_note_lines(doc: AiDoc, content: Content | None, source_name: str) -> list[str]:
    """产物「说明」页那几句。口径与 `_note_lines` 一致（2026-10-15 起不写模型怎么干的活）。"""
    lines = [f"来源：{source_name}"]
    if content is not None:
        lines.append(f"这份文件是：{content.zh}")
    if doc.doc_type:
        lines.append(f"看着是：{doc.doc_type}")
    lines.extend(_method_note_lines(doc.method, doc.note))
    lines.extend(doc.flags)
    return lines


def write_doc_xlsx(doc: AiDoc, out: Path, *, source_name: str = "",
                   content: Content | None = None) -> str:
    """`AiDoc` → 分页的 xlsx：信息 / 内容 / 其余的表 / 文字 / 说明。

    **空的页不摆**——摆一页空白表比不摆更容易让人以为「这份单据上就是没有」。
    """
    from bll.exports import _write_tables

    sheets: list[tuple[str, tuple, list[dict]]] = []
    if doc.fields:
        sheets.append(("信息", (("k", "项目"), ("v", "内容")),
                       [{"k": name, "v": value} for name, value in doc.fields]))
    main_i = max(range(len(doc.tables)), key=lambda i: len(doc.tables[i][2]), default=-1)
    used: set[str] = set()
    for i, (title, heads, rows) in enumerate(doc.tables):
        keys = [f"c{j}" for j in range(len(heads))]
        columns = tuple(zip(keys, [h or f"列{j + 1}" for j, h in enumerate(heads)]))
        name = "内容" if i == main_i else (title or f"表{i + 1}")
        while name in used:                       # 同名两张表会被写成一页，宁可后缀编号
            name = f"{name}_{i + 1}"
        used.add(name)
        sheets.append((name, columns, [dict(zip(keys, row)) for row in rows]))
    if doc.texts:
        sheets.append(("文字", (("t", "这是什么"), ("b", "原文")),
                       [{"t": title, "b": body} for title, body in doc.texts]))
    notes = _doc_note_lines(doc, content, source_name)
    sheets.append(("说明", (("n", "序"), ("t", "说明")),
                   [{"n": str(i), "t": t} for i, t in enumerate(notes, start=1)]))
    try:
        written = _write_tables(sheets, out)
    except OSError:
        return ""
    return str(written)


def export_scan_table_as(src: str | Path = "", *, scan_table=None, fmt: str = "xlsx",
                         layout_key: str = "", source_name: str = "",
                         conn: sqlite3.Connection | None = None,
                         out_path: str | Path | None = None,
                         **_ignored) -> tuple[str, str]:
    """**已经核对勾选过的料单表** + 选定的厂里版式 → xlsx / pdf / docx，零模型调用。

    2026-09-16：选了版式而手上已经有料单表时走这条，不再去问 qwen——料单表里每一格
    都是人核过的原值，再抄一遍既慢又可能和核过的那份对不上（同一份文件两个答案最糟）。
    """
    from bll.formats.excel_layouts import load_layout, rows_from_scan

    if scan_table is None:
        return "", "没有料单表，出不了这一份。"
    source_name = source_name or _src_label(src)
    layout = load_layout(layout_key)
    if not layout.ok:
        return "", layout.why or f"版式「{layout_key}」用不了。"
    headers, rows, said = rows_from_scan(scan_table, layout)
    if not rows:
        return "", "一行都没勾上，没有可转的内容。"
    table = AiTable(headers=headers, rows=rows, ok=True, needs_review=False,
                    layout=layout.key, flags=list(said),
                    method=f"按《{layout.title}》的版式逐格摆",
                    note=(f"料单表 {len(rows)} 行，按《{layout.title}》的表体版式摆。"
                          "值全是你核对勾选过的那一份，一个字没改"))
    return export_table(table, fmt=fmt, source_name=source_name, conn=conn, out_path=out_path)


def write_table_xlsx(table: AiTable, out: Path, *, source_name: str = "",
                     content: Content | None = None) -> str:
    """AiTable → xlsx：「内容」表按表头摆；「说明」表逐条印来源、方式、回查与截断提示。"""
    from bll.exports import _write_tables

    keys = [f"c{i}" for i in range(len(table.headers))]
    columns = tuple(zip(keys, [h or f"列{i + 1}" for i, h in enumerate(table.headers)]))
    items = [dict(zip(keys, row)) for row in table.rows]
    notes = (_note_lines(table, content, source_name) if content is not None
             else [f"来源：{source_name}", *_method_note_lines(table.method, table.note),
                   *table.flags])
    note_items = [{"n": str(i), "t": t} for i, t in enumerate(notes, start=1)]
    try:
        written = _write_tables([("内容", columns, items),
                                 ("说明", (("n", "序"), ("t", "说明")), note_items)], out)
    except OSError:
        return ""
    return str(written)


def export_drawing_pdf(src: str | Path, *, conn: sqlite3.Connection | None = None,
                       out_path: str | Path | None = None, page_mode: str = "auto",
                       progress: Callable[[str], None] | None = None,
                       should_stop=None, **_ignored) -> tuple[str, str]:
    """CAD 图纸 → PDF（2026-09-17 用户「dwg 没法转 pdf 和图片」）。

    分页怎么定、为什么不装新依赖，全在 `bll/dwg/to_pdf.py` 的文件头。
    `should_stop` 一路交到排版那一层（2026-10-04：原先被 `**_ignored` 吞掉，按停止没用）；
    进度按页报（「正在排版：第 i / n 页」），不再先许一句「一两分钟」。
    """
    from bll.dwg.to_pdf import render_pdf

    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = Path(str(src)).stem or "图纸"
    out = Path(out_path) if out_path else folder / f"{stem}_图纸_{clock.stamp()}.pdf"
    got = render_pdf(src, out, mode=page_mode, should_stop=should_stop, progress=progress)
    if not got.ok:
        return "", got.note or "这份图纸没转出来。"
    _register(conn, got.path)
    return got.path, f"已转成 PDF：{got.note}，出到 {Path(got.path).name}。"


def _unique(path: Path) -> Path:
    """同一秒里出两份同名的（`A.dwg` 与 `A.dxf`）不许互相盖掉：撞名就在后面接 _2、_3……"""
    if not path.exists():
        return path
    for k in range(2, 1000):
        cand = path.with_name(f"{path.stem}_{k}{path.suffix}")
        if not cand.exists():
            return cand
    return path


def export_drawings_pdf(paths, *, merge: bool, conn: sqlite3.Connection | None = None,
                        out_path: str | Path | None = None, should_stop=None,
                        progress: Callable[[str], None] | None = None,
                        names: list[str] | None = None, page_mode: str = "auto",
                        **_ignored) -> tuple[list[str], str]:
    """几份 CAD 图纸 → PDF：分开转（每份一份 PDF）或并成一份（2026-10-14 用户「放几份图纸转pdf的时候
    就问用户是分开转还是并成一份」）。返回 (产物路径列表, 一句话)；`merge=True` 时列表最多一份。

    - `page_mode`：分页办法（auto / sheet / layout / whole / tile），对每一份都管用（`bll/dwg/to_pdf`）；
    - `names`：产物命名与书签用的显示名（云端取回的件按内容寻址命名，路径的名字认不出是哪份）；没给按路径的名字；
    - `out_path`：并成一份时是那一份的路径；分开转时当**目录**用（给的是一个 .pdf 文件名就取它所在的目录）；
      都没给落导出目录；
    - 并成一份：一份画不出来就整份不出并点名（`to_pdf.render_pdfs`）；
    - 分开转：画不出来的那几份点名、其余照出；**按了停止就一份都不留**（已经出的也删掉，同图纸转图片那条：
      半套和整套从外观上分不出缺了哪几份），所以登记放在全部画完之后；
    - 登记照单份那一条（`doc_kind='converted'`）。
    """
    from bll.dwg.to_pdf import STOPPED_NOTE, render_pdf, render_pdfs

    items = _paths_of(paths) if paths else []
    if not items:
        return [], "没有要转的图纸。"
    given = list(names or [])
    shown = [str(given[i]) if i < len(given) and given[i] else p.name for i, p in enumerate(items)]
    try:
        folder = _out_dir()
    except OSError as exc:
        return [], f"导出目录建不出来：{errtext.said(exc)}"
    stamp = clock.stamp()

    if merge:
        first = Path(shown[0]).stem or "图纸"
        stem = first if len(items) == 1 else f"{first}等{len(items)}份"
        out = Path(out_path) if out_path else _unique(folder / f"{stem}_图纸_{stamp}.pdf")
        got = render_pdfs(items, out, mode=page_mode, names=shown, should_stop=should_stop,
                          progress=progress)
        if not got.ok:
            return [], got.note or "这几份图纸没并成一份。"
        _register(conn, got.path)
        return [got.path], (f"已把 {len(items)} 份图纸并成一份 PDF：共 {got.pages} 页，"
                            f"出到 {Path(got.path).name}。")

    if out_path:
        dest = Path(out_path)
        dest = dest.parent if dest.suffix.lower() == ".pdf" else dest
    else:
        dest = folder
    made: list[str] = []
    lines: list[str] = []
    failed: list[str] = []
    stopped = False
    for i, (p, name) in enumerate(zip(items, shown), start=1):
        if should_stop is not None and should_stop():
            stopped = True
            break
        prefix = f"第 {i} / {len(items)} 份「{name}」："
        say = (lambda text, _p=prefix: progress(_p + text)) if progress is not None else None
        target = _unique(dest / f"{Path(name).stem or '图纸'}_图纸_{stamp}.pdf")
        got = render_pdf(p, target, mode=page_mode, should_stop=should_stop, progress=say)
        if got.stopped:
            stopped = True
            break
        if not got.ok:
            failed.append(f"{name}：{(got.note or '没转出来。').rstrip('。')}")
            continue
        made.append(got.path)
        lines.append(f"{Path(got.path).name}（{got.note}）")
    if stopped:
        for one in made:
            try:
                Path(one).unlink()
            except OSError:
                pass
        return [], STOPPED_NOTE
    for one in made:
        _register(conn, one)
    bits = []
    if made:
        bits.append(f"已转成 {len(made)} 份 PDF：" + "、".join(lines) + "。")
    if failed:
        bits.append("没转出来的：" + "；".join(failed) + "。")
    return made, "".join(bits)


def export_drawing_images(src: str | Path, *, conn: sqlite3.Connection | None = None,
                          page_mode: str = "auto", dpi: int = 150,
                          progress: Callable[[str], None] | None = None,
                          should_stop=None, **_ignored) -> tuple[str, str]:
    """CAD 图纸 → PNG（一页一张）。**登记的是第一张**，其余在同一个目录里。

    `should_stop` / 进度同 `export_drawing_pdf`（2026-10-04）。
    """
    from bll.dwg.to_pdf import render_images

    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = Path(str(src)).stem or "图纸"
    got = render_images(src, folder, mode=page_mode, dpi=dpi, stem=f"{stem}_{clock.stamp()}",
                        should_stop=should_stop, progress=progress)
    if not got.ok:
        return "", got.note or "这份图纸没转出来。"
    for one in got.images:
        _register(conn, one)
    return got.images[0], f"已转成图片：{got.note}，出到 {Path(got.images[0]).name} 那一批。"


def pdf_to_images(src: str | Path, *, conn: sqlite3.Connection | None = None,
                  dpi: int = 150, progress: Callable[[str], None] | None = None,
                  should_stop=None, **_ignored) -> tuple[str, str]:
    """PDF → PNG（一页一张）。**不经过模型**，就是把每一页渲出来。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return "", "这台机器缺少 pypdfium2，出不了图片。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    p = Path(str(src))
    stem = f"{p.stem}_{clock.stamp()}"
    made: list[str] = []
    stopped = False
    from bll import pdfium_guard

    try:
        # pdfium 不是线程安全的（bll/pdfium_guard）：开、每一页渲染、关各在锁里一段；
        # 停不停、报进度、存 PNG 都在段外
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(p))
        try:
            with pdfium_guard.held():
                total = len(doc)
            for i in range(total):
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                if progress is not None:
                    progress(f"正在渲第 {i + 1} / {total} 页……")
                with pdfium_guard.held():     # 开页一段、渲染一段
                    page = doc[i]
                with pdfium_guard.held():
                    try:
                        img = pdfium_guard.render_pil(page, scale=max(0.5, float(dpi)) / 72.0)
                    finally:
                        page.close()
                one = folder / (f"{stem}_第{i + 1}页.png" if total > 1 else f"{stem}.png")
                img.save(str(one))
                made.append(str(one))
        finally:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(doc)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[any_export] PDF 渲图失败 {p}: {exc!r}", file=sys.stderr, flush=True)
        return "", "这份 PDF 渲不成图片（文件可能损坏或加了密）。"
    if stopped:
        # 停下来不留半套（同图纸转图片那条）：缺了后面几页的一批图片看不出缺了
        for one in made:
            try:
                Path(one).unlink()
            except OSError:
                pass
        return "", "已停下，这一次没有出文件。"
    if not made:
        return "", "这份 PDF 一页都没有。"
    for one in made:
        _register(conn, one)
    return made[0], (f"已转成图片：{len(made)} 张（{dpi} dpi），"
                     f"出到 {Path(made[0]).name} 那一批。")


def image_for_cad(src: str | Path) -> tuple[str, str]:
    """「图片转 CAD」那两条吃扫描件 PDF / gif / tif 时，先落一张 PNG 再交给原有出口。

    返回 (PNG 路径或原图路径, 错误说明)。**按内容判**（2026-09-16 用户「不要让后缀影响功能」）：
    原生就是 png / jpg 的原样返回，别的一律渲染 / 转码成 PNG。
    """
    from bll.formats.sniff import sniff

    p = Path(str(src))
    got = sniff(p)
    if not got.is_image_like:
        return "", (got.why or f"「{p.name}」是{got.zh}，不是图片也不是扫描件——"
                               "描图底与自动描线要的是一张图。")
    if got.kind == "image":
        try:
            head = p.open("rb").read(8)
        except OSError as exc:
            return "", f"这张图片读不了：{exc.strerror or '打不开'}"
        if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff"):
            return str(p), ""          # png / jpg 原有出口本来就认，不用转一道
    data, err = first_page_png(p)
    if err:
        return "", err
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    out = folder / f"{p.stem}_底图_{clock.stamp()}.png"
    try:
        out.write_bytes(data)
    except OSError as exc:
        return "", f"底图写不进导出目录：{errtext.said(exc)}"
    return str(out), ""


# 老名字 `export_content_xlsx`（转调 `export_content_as(fmt="xlsx")`）2026-10-04 卡顿与瘦身第五波删了：
# 它的注释说「AI 工具与已有用例还在用」，查实 AI 工具（bll/ai/file_tools）调的是 `export_content_as`，
# 只剩三条用例在用，用例改成直接调 `export_content_as(..., fmt="xlsx")`。

__all__ = ["AiDoc", "AiTable", "AiText", "Content", "DOC_KIND", "ExcelLayout", "TABLE_FORMATS",
           "export_content_as", "export_doc", "export_doc_with_layout", "export_drawings_pdf",
           "export_scan_table_as", "export_table", "export_text_file", "image_for_cad",
           "write_doc_xlsx", "write_table_xlsx"]
