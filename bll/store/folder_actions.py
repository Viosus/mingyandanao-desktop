# -*- coding: utf-8 -*-
"""资源页「对这几份文件 / 这几单做的事」：说法与那几步（2026-10-26 从 `activity/orders_activity.py` 挪出来，网页版同一份）。

真干活的一直在 bll（`stores.set_doc_kind`、`deletes.delete_files` / `delete_order`、`order_ops.*`、`importer.import_file`），
资源页只在外面包了几句：几份一起改单据类型那一句、删除前问的那一句、几单一起删的汇总、「放入已制合同」那一趟。
这几句挪到这里，电脑版转调，网页版服务端（`web/server/routers/resources_write.py`）用同一份——改字改这里，两边一起变。

只碰库与文件、不碰界面；`report(已传, 总, 文件名)` 由调用方给（电脑版是 `UploadTask` 的进度，网页是任务器的进度）。
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any, Callable, Optional

#: 「放入已制合同」那一趟的叫法（底栏进度环、退出确认里说的那个动词）
FINAL_IMPORT_LABEL = "放入已制合同"
#: 订单号那颗键：这一单还没有号写「填订单号」，有号写「改订单号」（2026-10-23）
FILL_NO_LABEL = "填订单号"
CHANGE_NO_LABEL = "改订单号"
#: 「订单号」那一窗（2026-12-12 一个文件夹几个订单号，`ui/widgets/order_numbers_dialog.py`）：两列的名字、第一行与后面几行
#: 「用作」那一格写的字、几颗键的名字（铁律 12：只有名字）
ORDER_NOS_COLUMNS = ("用作", "号")
ORDER_NO_PRIMARY = "订单号"
ORDER_NO_EXTRA = "另记"
ORDER_NO_ADD = "加一个号"
ORDER_NO_DROP = "删掉选中的号"
ORDER_NO_MAKE_PRIMARY = "设为订单号"
ORDER_NO_OK = "确定"
ORDER_NO_NONE_PICKED = "没有选中号。"

#: 「归到订单」那一扇：标题、问句、第一项（取消归属）
BIND_TITLE = "归到哪一单"
BIND_PROMPT = "把选中的记录归到"
UNBIND_LABEL = "（取消归属）"

NO_FILES_PICKED = "没有选中文件，单据类型没改。"
NO_DELETE_PICKED = "没有选中要删除的文件。"
NO_ORDER_PICKED = "没有选中订单。"


#: 「改单据类型」那一扇
DOC_KIND_TITLE = "改单据类型"


def doc_kind_prompt(count: int) -> str:
    return f"把选中的 {int(count)} 份文件改成："


def doc_kinds_said(count: int, kind: str) -> str:
    """几份一起改单据类型时那一句（一份时说 `stores.set_doc_kind` 自己那一句）。"""
    from bll.store.customer_overview import DOC_KIND_ZH

    return f"已把 {count} 份文件的单据类型改成「{DOC_KIND_ZH.get(kind, kind)}」。"


def set_doc_kinds(conn, file_ids, kind: str) -> str:
    """把几份文件的单据类型改成 `kind`。回中文一句（一份时是那一份自己的那句）。"""
    from bll.store import stores

    ids = [int(fid) for fid in (file_ids or [])]
    if not ids:
        return NO_FILES_PICKED
    saids = [stores.set_doc_kind(conn, fid, kind) for fid in ids]
    if len(saids) == 1:
        return saids[0]
    return _doc_kinds_result(saids, kind)


#: `stores.set_doc_kind` 真改了的那一句的开头（「单据类型已从「X」改成「Y」。」）；别的都是没改的那几种
_CHANGED_HEAD = "单据类型已从"


def _doc_kinds_result(saids: list[str], kind: str) -> str:
    """几份一起改单据类型的结果（2026-11-08）：**只数真改了的**。原先一律说「已把 N 份…改成」，而知识库原件
    （`stores.KB_KIND_LOCKED_SAID`）、本来就是这个类型的、已经不在的那几份根本没改；没改的按原因数出来接在后面。"""
    from bll.store import stores
    from bll.store.customer_overview import DOC_KIND_ZH, KB_ORIGINAL_KIND

    if kind not in DOC_KIND_ZH or kind == KB_ORIGINAL_KIND:
        return saids[0]                       # 认不得的类型 / 不许改成原件：整批同一句，照它说
    done = sum(1 for s in saids if s.startswith(_CHANGED_HEAD))
    kb = sum(1 for s in saids if s == stores.KB_KIND_LOCKED_SAID)
    same = sum(1 for s in saids if s.endswith("没有改动。"))
    gone = sum(1 for s in saids if s.startswith("没有 id 为"))
    other = len(saids) - done - kb - same - gone
    if done == len(saids):
        return doc_kinds_said(done, kind)
    why = [text for n, text in ((kb, f"{kb} 份是知识库里的原件"),
                                (same, f"{same} 份本来就是「{DOC_KIND_ZH[kind]}」"),
                                (gone, f"{gone} 份已经不在了"),
                                (other, f"{other} 份没改成")) if n]
    if done:
        return doc_kinds_said(done, kind) + f"另有 {'、'.join(why)}，没有改。"
    return f"单据类型没有改：{'、'.join(why)}。"


def delete_files_question(names: list[str], count: int) -> str:
    """删除文件之前问的那一句：只留问题与对象名（铁律 12；2026-10-15 起「解析出的…会一起删掉」那半句也删了）。
    `names` 是要删的那几份的文件名（最多摆 5 个），`count` 是一共几份。"""
    shown = [str(n) for n in (names or [])][:5]
    more = f" 等 {count} 份" if count > 5 else ""
    return f"要删除 {'、'.join(shown)}{more} 吗？"


def delete_order_question(order_no: str, who: str) -> str:
    """删除一单之前问的那一句：有号说「订单号「X」这一单」（光说「删除订单号「X」」像是只删那个号），没号说是哪一单。"""
    no = str(order_no or "").strip()
    return f"删除{f'订单号「{no}」这一单' if no else who}？"


def delete_rows_question(count: int, label: str) -> str:
    """右键菜单「从列表中删除」问的那一句（`ui/widgets/table_menu.py`，订单、文件……都是这一句）：只留问题与对象。"""
    return f"从列表中删除选中的 {int(count)} 条{label}？"


def delete_orders(conn, order_ids) -> str:
    """删几单（只删这几单本身，名下单据全保留，`deletes.delete_order`）。回逐单的那几句接起来。"""
    from bll.store.deletes import delete_order

    ids = [int(oid) for oid in (order_ids or [])]
    if not ids:
        return NO_ORDER_PICKED
    saids = [delete_order(conn, oid) for oid in ids]
    return "；".join(s for s in saids if s) or f"已删除 {len(ids)} 单。"


def _accepts_progress(fn: Callable[..., Any]) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    if "progress" in params:
        return True
    return any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def put_final_contracts(conn, paths: list[str], oid: int, customer: str,
                        report: Optional[Callable[..., Any]] = None) -> tuple[list, str, bool]:
    """「放入已制合同」那一趟（2026-10-19）：逐份登记档案（**不解析**——成品合同是厂里自己开的，不进任何解析表）+ 上云 +
    单据类型记成已制合同（`stores.set_doc_kind`，更改记录里有一笔）。回 `(放成的几份, 一句汇总, 放成了没有)`。
    同一份文件早先当「合同」导进过这一单的（sha 与路径都相同），登记那一步拿回的是原来那一行，只改它的单据类型。"""
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    return put_tab_files(conn, paths, oid, customer, FINAL_CONTRACT_KIND, "已制合同", report)


def put_tab_files(conn, paths: list[str], oid: int, customer: str, kind: str, where: str,
                  report: Optional[Callable[..., Any]] = None) -> tuple[list, str, bool]:
    """把电脑上的几份放进这一单文件夹专门那一格（已制合同 / 外协，2026-12-07 抽出来）：逐份登记档案（不解析）+ 上云 +
    单据类型记成 `kind`。`where` 是那一格的名字（「已放入已制合同 N 份」「已放入外协 N 份」）。回同 `put_final_contracts`。"""
    from bll.sources.importer import import_file
    from bll.store import stores

    done, bad, cloud = [], [], []
    for p in paths or []:
        name = Path(p).name
        kwargs: dict = {}
        if report is not None and _accepts_progress(import_file):
            kwargs["progress"] = (lambda n: (lambda sent, total: report(sent, total, n)))(name)
        res = import_file(conn, p, parse=False, order_id=int(oid), customer=customer, **kwargs)
        if not res.ok or res.file_id is None:
            bad.append(f"{name}：{res.message}")
            continue
        stores.set_doc_kind(conn, int(res.file_id), kind)
        done.append(res)
        if getattr(res, "cloud_note", ""):
            cloud.append(f"{name}：{res.cloud_note}")
    bits = []
    if done:
        bits.append(f"已放入{where} {len(done)} 份")
    if bad:
        bits.append(f"没放进去 {len(bad)} 份（" + "；".join(bad) + "）")
    said = "，".join(bits) + "。"
    if cloud:
        said += " " + "；".join(cloud)
    return done, said, bool(done)
