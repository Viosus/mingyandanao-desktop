"""订单助手：这一单到了哪一步（2026-12-09，零模型）。

输入审单详情的结论（`bll/inbox/service.InboxResult`）与这个文件夹此刻的几样事实（`FolderFacts`，资源页交来，
界面线程上不连库）。阶段：

- `reading`：结论还没出来、或模型还在读文件——先不弹（读完那一次再说）；
- `no_files`：文件夹里还没有文件——不弹；
- `gaps`：还有要人办的（算缺的项、有冲突、待确认、世上没有的玻璃）；
- `settled`：资料齐了，但这个人看不了价、出不了合同（剩下的只有「信息收集完全」）；
- `need_contract`：资料齐了、合同预览还没让整理功能填过；
- `need_final`：合同已填好，等人看过放进已制合同；
- `ready_erp`：已制合同在了、ERP 能用、这一单还没录过；
- `done`：录过 ERP、或已有订单号、或 ERP 没配好而已制合同在了——不弹。

2026-12-12 起一个文件夹几份已制合同各录一次 ERP（`bll/erp_entry` 一份一行）：资源页交来 `finals_left`（还有几份没录，
`erp_entry.finals_left`；文件夹上有认不出是哪一份录出来的号——人手填的——当 0，不替人催）时照它判 `ready_erp` / `done`；
没交（-1）照原先那条：有订单号、或待录入单录完了就是 `done`。

「齐了」= 算缺的项 0、有冲突 0、待确认 0、世上没有的玻璃 0。可不填的没收到、工艺审核外协 / 要确认、
与内控 / 国标不同只摆在「要核一下的」、不挡（拍板时说过：那几样只摆出来，由人定）。
"""

from __future__ import annotations

from dataclasses import dataclass

READING = "reading"
NO_FILES = "no_files"
GAPS = "gaps"
SETTLED = "settled"
NEED_CONTRACT = "need_contract"
NEED_FINAL = "need_final"
READY_ERP = "ready_erp"
DONE = "done"

#: 这几种阶段算「有事要办」：自动打开 AI 栏、挂红点
POPUP = (GAPS, NEED_CONTRACT, NEED_FINAL, READY_ERP)

#: 合同预览那一份草稿的状态（`activity/contract_drafts.DraftBoard.state`）
DRAFT_QUEUED = "queued"
DRAFT_RUNNING = "running"
DRAFT_READY = "ready"
DRAFT_FAILED = "failed"


@dataclass
class FolderFacts:
    """资源页交来的这个文件夹此刻的几样事实（都是缓存里现成的，不连库）。"""

    order_id: int
    status: str = ""               # orders.status 的码（collecting / topping_up / complete / supplemented:N）
    order_no: str = ""             # 订单号；空 = 还没有
    priced: bool = True            # 这个人看不看得了价（看不了出不了合同）
    draft: str = ""                # 合同预览那一份草稿：queued / running / ready / failed / 空 = 没填过
    draft_why: str = ""            # 没填成的原因
    preview_blanks: tuple = ()     # 合同预览上空着的格名（预览摆的是合同那一种时才有）
    preview_ready: bool = False    # 合同预览摆的是这一单、这一份能存（`Preview.ok` 且是整理功能填的那一份）
    erp_usable: bool = False       # 本厂资料有 ERP 地址、岗位用得了录入 ERP
    erp_status: str = ""           # 待录入单的状态（done = 已录过）
    erp_order_no: str = ""         # 录进 ERP 之后 ERP 给的号
    finals_left: int = -1          # 已制合同里还有几份没录进 ERP（`erp_entry.finals_left`）；-1 = 不知道（照订单号判）
    final_name: str = ""           # 合同预览那一份放进已制合同时叫什么（订单号_版式名，同 `assist_finalize`；2026-12-12 问人那一题用）
    preview_layout: str = ""       # 合同预览此刻摆的是哪一种版式（2026-12-14 项目里的一批：「提料单转本厂订单」那一题看它）


def open_problems(res) -> bool:
    """还有要人办的吗：算缺的项、有冲突、待确认、世上没有的玻璃。"""
    if res is None:
        return False
    t = res.tally
    return bool(t.missing or t.conflict or t.to_confirm or (res.nonexistent or ()))


def complete_marked(status: str) -> bool:
    """这一单标过「信息收集完全」了吗（`card_text.canonical_status`）。"""
    from bll.widgets import card_text

    return card_text.canonical_status(status) == "complete"


def compute(res, facts: FolderFacts) -> str:
    """这一单到了哪一步。"""
    if res is None or getattr(res, "reading", False) or not getattr(res, "items", None):
        return READING
    if res.final_files:
        if facts.erp_usable and facts.finals_left >= 0:
            return READY_ERP if facts.finals_left else DONE
        if facts.erp_usable and not facts.order_no and facts.erp_status != "done":
            return READY_ERP
        return DONE
    if not res.files:
        return NO_FILES
    if open_problems(res):
        return GAPS
    if not facts.priced:
        return SETTLED
    if facts.draft == DRAFT_READY and facts.preview_ready:
        return NEED_FINAL
    return NEED_CONTRACT


def wants_attention(stage: str, facts: FolderFacts) -> bool:
    """这一单有没有事要办（自动打开 AI 栏、挂红点按它）。资料齐了而看不了价的，只剩「信息收集完全」没标时算。"""
    if stage in POPUP:
        return True
    return stage == SETTLED and not complete_marked(facts.status)


def step_index(stage: str, res=None, facts: FolderFacts | None = None) -> int:
    """阶段条上亮第几格（0 起，`text.STEPS` 六格）；全做完是 6（六格都算做了）。只剩疑惑项（有冲突、待确认、世上没有的玻璃）
    时亮「定疑惑项」；资料齐了、还没标「信息收集完全」时亮那一格（2026-12-12 起它是单独一步，给了 `facts` 才判得出，
    没给照标过算）。"""
    if stage == GAPS:
        return 0 if (res is not None and res.tally.missing) else 1
    if stage in (SETTLED, NEED_CONTRACT):
        return 2 if (facts is not None and not complete_marked(facts.status)) else 3
    if stage == NEED_FINAL:
        return 4
    if stage == READY_ERP:
        return 5
    if stage == DONE:
        return 6
    return 0


def actions(stage: str, facts: FolderFacts, *, ask_customer: bool = False) -> tuple:
    """卡片底下摆哪几颗动作键（按这个先后）：copy_ask / complete / fill / refill / final / erp。"""
    out: list[str] = []
    if stage == GAPS and ask_customer:
        out.append("copy_ask")
    if stage in (SETTLED, NEED_CONTRACT, NEED_FINAL) and not complete_marked(facts.status):
        out.append("complete")
    if stage == NEED_CONTRACT and facts.draft not in (DRAFT_QUEUED, DRAFT_RUNNING):
        out.append("fill")
    if stage == NEED_FINAL:
        out += ["refill", "final"]
    if stage == READY_ERP:
        out.append("erp")
    return tuple(out)
