"""「从这一单的文件里选」：核对页与整理页那两扇挑文件的窗共用的那一半（2026-10-04 卡顿与瘦身第五波 W21）。

2026-10-26 网页版第 3 期从 `activity/order_file_choices.py` 挪到 bll（网页版核对页「从这一单的文件里选」同一份）；
`activity/order_file_choices` 留着转引同几个名字（整理页、核对页照旧从那儿取）。

为什么要有这个模块（F11-3「一单有哪些文件」六处各写一份）
--------------------------------------------------------
两扇窗原先各写一份 SQL 与标注：
- 核对页（`check_activity.order_file_rows_or_why`）只认 files.order_id、只排除 export / ledger
  ——后来加的转格式产物与图纸文字清单漏了网，人能把自己转出来的东西当客户单据挑进核对框；
- 整理页（`format_activity._order_files`）只认 files.order_id、一类都不排除，行上还把英文码原样印出来
  （「drawing_sheets　…」「converted　…」，铁律 6）。
两扇都挑不到**只经任务单挂上这一单**的那份 PDF（一份任务单 PDF 采用了几单时 files.order_id 是空的，
importer 那条），而资源页这一单的文件夹里明明列着它。

口径
----
- **哪几份**只认 `customer_overview.order_file_rows`（五路并集）——与资源页文件夹、AI 收件箱同一份判据。
  两扇窗只差本系统出的产物列哪几种，各自的理由：
  - **核对页那扇只不列导出文书与台账**（`skip_kinds=CHECK_PICKER_SKIPS`）：它 2026-09-11 立的口径就是
    「不含导出产物与台账」，f460897 的 SQL 也只排除这两样。转格式产物与图纸文字清单照列——是人从客户单据
    转出来、存进本单的，核对时正可能要拿它比（第五波第一版连它们一起不列，等于拿掉一样原有的能力，复核改回）。
  - **整理页那扇列**（`include_outputs=True`，2026-10-04 复核改的）：整理页自己有「存进本单（云文件夹）」，
    存进来的转格式产物与图纸文字清单在资源页文件夹、Ctrl+K、交付页（只列导出文书）都不出现——这扇窗
    再不列，换一台机器就没有任何页面挑得回它们，而存的那一刻提示条刚说过「已存进合同号 X 名下并上云」。
    第一版照核对页不列，点开就是「合同号 X 的文件夹里没有文件」。它 2026-09-16 起本来就「列这一单名下的
    全部文件、不按后缀筛」；产物行上写的是中文单据类型（「转格式产物」「图纸文字清单」「导出产物」
    「台账导出」），与客户来的件分得开。
- **每一行怎么写**只认 `choice_label`：「单据类型中文　文件名　（在哪儿）」。单据类型走 `doc_kind_zh`
  （翻不出写「未知类型」，不印英文码），文件名走 `bll/ai/tools.name_of`（取法只此一份）。
- **空列表不等于「没有文件」**（2026-09-15）：公司库要登录才连，没登录时 `db.connect()` 抛
  DbUnavailable，原因原样放在第二格带回去，调用方照说，不说成「没有文件」。
- 窗本身仍各是各的：核对页能多选、几份一起取回进框；整理页只挑一份、取回后进转换框。两半做的事
  不一样，硬并成一扇窗只会多出一堆开关。取件都走 `blobs.materialize`（核对页经 `ensure_local` 这个留名）。
- 只读，零 Qt；连库一次、读完就关。
"""

from __future__ import annotations

from bll import errtext

#: 「在哪儿」的三种说法（2026-09-15 收口，原先两页各写一份）：本机缓存 = 已经取回来过、点了马上能用；
#: 云端 = 要现取；还没上云 = 只在导入它的那台机器上。**不探本机两列路径**——真取件一律走 materialize。
WHERE_CACHED = "本机缓存"
WHERE_CLOUD = "云端"
WHERE_NOT_UPLOADED = "还没上云"


def list_order_files(order_id, *, include_outputs: bool = False,
                     skip_kinds: tuple[str, ...] | None = None) -> tuple[list[dict], str]:
    """这一单名下可挑的文件 + 「为什么列不出来」（列得出来时是空串）。

    `include_outputs` / `skip_kinds`：本系统出的产物列哪几种（见文件头：核对页只不列导出文书与台账、整理页全列）。
    每一行是 `order_file_rows` 的那几列，外加：`name`（显示名）、`kind_zh`（单据类型中文）、
    `cached`（本机缓存里有没有）、`backup`（还没上云）、`local`（= cached，老名字）、`where`（在哪儿）。
    按文件 id 升序。
    """
    from bll.ai.tools import name_of
    from bll.store import blobs, db
    from bll.store.customer_overview import doc_kind_zh, order_file_rows

    try:
        conn = db.connect()
    except OSError as exc:
        return [], f"列不出这一单的文件——{errtext.said(exc)}"
    try:
        rows = order_file_rows(conn, int(order_id), include_outputs=include_outputs, skip_kinds=skip_kinds)
    finally:
        conn.close()
    for r in rows:
        r["name"] = name_of(r) or "（无文件名）"
        r["kind_zh"] = doc_kind_zh(r.get("doc_kind"))
        r["cached"] = blobs.is_cached(r)
        r["backup"] = not str(r.get("oss_key") or "").strip()
        r["local"] = r["cached"]
        r["where"] = where_of(r)
    return rows, ""


def where_of(row: dict) -> str:
    """这一份在哪儿（见 `WHERE_*`）：取回来过的看 `cached`，其余看有没有云端对象键。"""
    if row.get("cached"):
        return WHERE_CACHED
    if str(row.get("oss_key") or "").strip():
        return WHERE_CLOUD
    return WHERE_NOT_UPLOADED


def choice_label(row: dict) -> str:
    """挑选窗里一行怎么写：「单据类型　文件名　（在哪儿）」。两扇窗同一句。"""
    kind = str(row.get("kind_zh") or "")
    name = str(row.get("name") or "")
    return f"{kind}　{name}　（{row.get('where') or where_of(row)}）"
