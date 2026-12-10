"""表单「生成」那一下：按表单种类出单据、把出错说成人话（2026-10-26 网页版第 2 期从 `activity/form_flow.py` 挪来）。

为什么挪：网页版的表单页点「确认执行」之后要出**同一份**单据、说**同一句**结果——合同出哪几种版式、一份出不来不拖掉
另一份、订单只出 Excel、别的表单走 docx、没登录说「打不开数据库」而不是「文件写不出去」——而网页版服务端在 Linux 上
没有 Qt，import 不了 `activity/form_flow.py`。两边各抄一份迟早对不上，所以收进这里，电脑版 `FormFlowMixin` 转调，
字一个没改。

三种表单（2026-09-14 用户「导出订单和导出合同是两回事」）：
- `contract`（有单）：厂里的《加工承揽合同》（Excel，逐片明细）与 / 或客户那份大合同（Word，按配置汇总），
  在表单「合同版式」里选（`bll/forms.CONTRACT_FORMATS`，认不得的两份都出）；**一份出不来不该把另一份也拖掉**：
  逐份收结果，都失败才算没出成；
- `order`（有单）：厂里那张订单（Excel）。与合同**不是一种单据**，别合并；
- 别的：照 forms.yaml 的 `template` 出 docx（`bll/exports_docx.render_form_docx`）。
取数都在各自的 render 函数里（按订单号取明细与报价，`exports_order.collect_order_sheet` 那一份），两份文书的数字对得上；
缺项单据里照样空着、不编（铁律 3）；2026-10-15 起说明后面不再接「单据里空着的：」那一串（界面上不留提醒）。
带价单据：没有看价权限时各 render 抛 PermissionError（中文），这里原样说出来。

每个 render 自己开库（同电脑版：调用方手上没有连接）；网页版在后台任务里调，这一次请求的人随上下文带进来。
纯 bll、零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext


def render_order_doc(order_id: int, values: dict) -> tuple[list[Path], str]:
    """订单（Excel）。返回 (路径列表, 说明)。"""
    from bll.exports_order_xls import render_order_xlsx
    from bll.store import db

    conn = db.connect()
    try:
        path, _missing, note = render_order_xlsx(conn, int(order_id), values)
    finally:
        conn.close()
    return [path], note


def render_contract_docs(order_id: int, values: dict) -> tuple[list[Path], str]:
    """合同版订单文书。返回 (路径列表, 说明)。两种版式（2026-09-14 用户「必须按照那两个格式来」）：
    `xlsx` = 厂里的《加工承揽合同》，客户签字盖章回传的就是这一份；`docx` = 客户那份大合同。
    逐份收结果，都失败才把错误抛给调用方（ValueError，原因用「；」接起来）。"""
    from bll.forms import contract_kinds
    from bll.store import db

    paths: list = []
    notes: list[str] = []
    failed: list[str] = []
    conn = db.connect()
    try:
        for kind in contract_kinds(values):
            if kind == "xlsx":
                from bll.exports_contract_xls import render_contract_xlsx as render
                title = "加工承揽合同"
            else:
                from bll.exports_contract import render_contract_docx as render
                title = "大合同"
            try:
                path, _missing, note = render(conn, int(order_id), values)
            except (RuntimeError, ValueError, OSError) as exc:
                failed.append(f"{title}没出成：{errtext.said(exc)}")
                continue
            paths.append(path)
            notes.append(f"【{title}】{note}")
    finally:
        conn.close()
    if not paths:
        raise ValueError("；".join(failed) or "订单文书没有生成。")
    return paths, chr(10).join(notes + failed)


def render_spec(spec, values: dict) -> tuple[list[Path], str]:
    """按表单种类出单据。返回 (路径列表, 说明)；出不成抛异常（由 `generate` 说成人话）。"""
    if spec.key == "contract" and spec.order_id is not None:
        return render_contract_docs(int(spec.order_id), values)
    if spec.key == "order" and spec.order_id is not None:
        return render_order_doc(int(spec.order_id), values)
    from bll.exports_docx import render_form_docx

    labels = {f.key: f.label for f in spec.all_fields()}
    path, note = render_form_docx(values, title=spec.title, template_name=spec.template, labels=labels)
    return [path], note


@dataclass
class Generated:
    """生成那一下的结果：成没成、出了哪几份、说明；没成时 `said` 是那一句原因。"""

    ok: bool
    paths: list = field(default_factory=list)
    note: str = ""
    said: str = ""


def generate(spec, values: dict) -> Generated:
    """出单据，异常一律说成人话（铁律 6）。顺序要紧：PermissionError 是 OSError 的子类，得先接；
    没登录时各 render 里的 `db.connect()` 抛 DbUnavailable——它也是 OSError 子类，原先落进「文件写不出去」
    （原因对、标签错，2026-09-15），所以单接一道「打不开数据库」。"""
    from bll.store.dbapi import DbUnavailable

    try:
        paths, note = render_spec(spec, values)
    except (RuntimeError, ValueError, PermissionError) as exc:
        return Generated(False, said=errtext.said(exc))
    except DbUnavailable as exc:
        return Generated(False, said=f"打不开数据库：{errtext.said(exc)}")
    except OSError as exc:
        return Generated(False, said=f"文件写不出去：{errtext.said(exc)}")
    return Generated(True, paths=list(paths), note=note)


def generated_said(listed: list[str], note: str) -> str:
    """出成了那一句：「已生成：」+ 每份一行 + 说明。电脑版列本机路径，网页版列文件名（文件在服务器上，下载靠文件那一行）。"""
    return f"已生成：{chr(10)}{chr(10).join(str(p) for p in listed)}{chr(10)}{note}"


def notice_said(spec, path) -> str:
    """电脑版表单页底下每份文件那一行。"""
    return f"已生成{spec.title}：{path}"


#: 表单卡片上「取消」那一下 / 确认卡上点了「取消」那一下的结果
CANCELLED_SAID = "已取消，什么都没生成。"
DECLINED_SAID = "已取消，没有生成文件。"
