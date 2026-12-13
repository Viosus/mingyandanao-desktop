"""ERP 里删掉了的订单：订单文件夹上的订单号与录入状态跟着清掉（2026-12-13）。

由来
----
用户 2026-12-13：「在erp里删除了订单以后订单文件夹的订单号和录入状态都没刷新」。录进 ERP 之后，待录入单（`bll/erp_entry`）
记着「已录入」与那张单的号、单据 ID，号写回了文件夹（`order_ops.fill_order_no` / `add_order_no`）；营运在 ERP 里把单删了，
明言大脑这边一样都不知道：文件夹上还挂着那个号，「已制合同」那一行还写着已录入，再点「录进 ERP」被拦下说「已经录进 ERP 了」。

做什么
------
- `find_gone`：这一行待录入单记着的每一张单（`erp_entry.recorded_orders`）按号到 ERP 查一遍（`/SellOrder/List?DJNo=`，同录的时候
  接着录那一步）。**查不到 = 没了**；查到了、单据 ID 对不上 = 号被 ERP 重新发给了别的单（ERP 会把删掉的号再发出去，2026-11-18 实见），
  原来那张也是没了。记账里没有单据 ID 的（老的、手造的）照客户编号认，两样都没有的当还在（认不出就不动）。
- `forget`：没了的那几张从待录入单里拿掉（`erp_entry.forget_numbers`：全没了退回「待录入」），文件夹上的这几个号整组换掉
  （`order_ops.set_order_numbers`，变更日志写「ERP 里这张单已经删了」；人手填的、别的已制合同录出来的号一个不动）。
- `check_order`：一单的那几行一起核（资源页进文件夹之后在后台跑、「录进 ERP」读 ERP 之前跑）。

口径
----
- **只在 ERP 明确答了才动**（同车间「ERP 里没有了」那条）：连不上、超时、ERP 报错一律抛 `ErpError`，一个字不改。
- 号与录入状态只照 ERP 拿掉，不替人新录；再录一次照常走「录进 ERP」那一窗。
- 结果只说一句事实（铁律 12），纯 bll、零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.erp_api import catalog
from bll.erp_api.session import ErpError

#: 文件夹上的号跟着拿掉时变更日志写的来历
GONE_NOTE = "ERP 里这张单已经删了"


def _s(value) -> str:
    return str(value or "").strip()


@dataclass
class Checked:
    """一行待录入单核下来：`gone` ERP 里没了的号（含 `reissued`：号还在、已是另一张单）；`alive` 还在的。"""
    gone: list = field(default_factory=list)
    reissued: list = field(default_factory=list)
    alive: list = field(default_factory=list)


def _head(session, djno: str) -> dict | None:
    rows = catalog.records(session.get_json("/SellOrder/List", {"DJNo": djno, "page": 1, "start": 0, "limit": 5}))
    want = djno.upper()
    return next((r for r in rows if _s(r.get("DJNo")).upper() == want), None)


def _still_ours(head: dict, rec: dict) -> bool:
    """ERP 里这个号的单是不是记账里那一张：单据 ID 一样才算（号会被重新发出去，ID 不会）；记账没有 ID 的照客户编号认，
    两样都没有的认不出——当还在（宁可不动）。"""
    if rec.get("djid"):
        try:
            return int(head.get("DJID") or 0) == int(rec["djid"])
        except (TypeError, ValueError):
            return False
    if _s(rec.get("ctno")):
        return _s(head.get("CTNo")) == _s(rec["ctno"])
    return True


def find_gone(session, values: dict | None, *, should_stop=None) -> Checked:
    """这一行待录入单记着的那几张单在 ERP 里还在不在。ERP 没答成抛 ErpError（按了停止是 code stopped）。"""
    from bll import erp_entry

    out = Checked()
    for rec in erp_entry.recorded_orders(values):
        if should_stop is not None and should_stop():
            raise ErpError("已停下来了。", code="stopped")
        head = _head(session, rec["djno"])
        if head is None:
            out.gone.append(rec["djno"])
        elif not _still_ours(head, rec):
            out.gone.append(rec["djno"])
            out.reissued.append(rec["djno"])
        else:
            out.alive.append(rec["djno"])
    return out


def gone_said(numbers, reissued=(), *, folder_cleared: bool = False) -> str:
    """拿掉之后那一句（事实）：「ERP 里已经没有 JX… 这张单了，订单号与录入状态已清掉。」"""
    shown = [f"{n}（这个号现在是 ERP 里的另一张单）" if n in set(reissued or ()) else n for n in numbers]
    what = "订单号与录入状态" if folder_cleared else "录入状态"
    return f"ERP 里已经没有 {'、'.join(shown)} 这张单了，{what}已清掉。"


def forget(conn, order_id, key: str, checked: Checked) -> str:
    """把 `checked.gone` 从这一行待录入单与文件夹上拿掉，回一句结果；什么都没拿掉回空串。"""
    from bll import erp_entry
    from bll.store import order_ops

    if not checked.gone:
        return ""
    dropped = erp_entry.forget_numbers(conn, order_id, key, checked.gone)
    if not dropped:
        return ""
    current = order_ops.order_numbers(conn, int(order_id))
    keep = [n for n in current if order_ops.normalize_order_no(n) not in set(dropped)]
    cleared = False
    tail = ""
    if keep != current:
        try:
            order_ops.set_order_numbers(conn, int(order_id), keep, expected=current, note=GONE_NOTE)
            cleared = True
        except ValueError as exc:                      # 这一下别的电脑刚改过号：号不动，照实说
            tail = f"文件夹上的号没有拿掉：{str(exc).rstrip('。')}。"
    said = gone_said(dropped, [n for n in checked.reissued if n in dropped], folder_cleared=cleared)
    return said + tail


def check_order(session, conn, order_id, *, file_id=None, should_stop=None) -> str:
    """一单记着 ERP 单号的那几行待录入单都核一遍（给了 `file_id` 只核那一份已制合同的那一行）；ERP 里没了的照 `forget` 清掉。
    回一句结果（几行的接在一起），什么都没清回空串。ERP 没答成抛 ErpError——一个字都不改（之前那几行已经清掉的照旧算数）。"""
    from bll import erp_entry

    if order_id is None:
        return ""
    rows = erp_entry.numbered_rows(conn, order_id)
    if file_id is not None:
        key = erp_entry.key_of(conn, order_id, file_id)
        rows = {k: v for k, v in rows.items() if k == key}
    said = []
    for key, values in rows.items():
        got = forget(conn, order_id, key, find_gone(session, values, should_stop=should_stop))
        if got:
            said.append(got)
    return "".join(said)
