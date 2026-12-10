"""整理页的转换队列：点一次「确认转换」= 一条任务（2026-10-21 用户拍板「可以全做」）。

来历：用户让调研黑湖科技的 Agent 工作台（左边「任务队列 / 当前任务 / 已归档」，处理中逐步打勾）。
我们这边整理页一次只能转一份，转着的时候再点「确认转换」只得到「上一份还在转。」；合同填表走 max 模型、
一份 40～120 秒，人只能干等着看一个转圈。所以：

- **转着的时候再点「确认转换」不拦，排进队**：前一条转完自动接着转下一条（一次只转一条）。
- **排队那一刻就把这一次转换完整定下来**（`ConvertJob.params`）：来源文件（选了页的副本、转正的副本已经顶掉原件）、
  转成什么、第二个框那一条、「其他」那张空白表、临时信息的字、每份 Excel 勾了哪几张表、两步式确认过的比例、
  核对过的料单表（复制一份）……凡是开跑时原先从页面上读的，都在这里存一份——人排完队又换了框里的文件，
  排着的那一条照排队那一刻的文件转。这是这一笔最要紧的一条正确性，`tests/test_format_queue_offscreen.py` 钉着。
- **人要点的那几道确认照旧在点的那一刻走完**（方向确认窗、选页、`_convert_blocked`、按图上比例的两步式、
  逐格核对窗、几份图纸分开转还是并成一份），过了才排进队；拦下来的不排。
- **缺漏确认窗不弹在人正在做的事上面**：排着轮到的那一条填完了、缺格子，停在「待补 N 格」，人点那一条才弹；
  点「先不出」= 这一条作废；后面的照常往下转（一条等人，不卡住整个队）。只有一条、而且人就在这一页上时，
  照原先的样子当场弹（判据在 `FormatActivity._pop_now`）。
- 一份文件、不排队时的行为逐字不变：队列空着时排进去的那一条当场开跑，走的还是原来那几个出口与收尾。

分步进度（同一天用户要的第二件）：在转的那一条显示走到哪一步，**步骤名是中性的、不拿 AI 当主语**
（2026-10-15「不说 AI 怎么干的活」放行的就是不提 AI 的中性进度）。只有三步：「读原件」「填表」「出文件」，
不经过模型的转法两步：「读原件」「出文件」。**判据只在这一处**：
- 开跑 = 「读原件」；
- 经过模型的那几条，bll 读完原件那一刻会报一句带「已读出」的进度（`any_export` 的五处、`final_sheet` 一处），
  看见它 = 「填表」（`READ_DONE_MARK`，`note_progress`）；
- 线程交回结果（文件写好了 / 单据填好了）= 「出文件」；落进右栏 = 全打勾。没成的停在没成的那一步
  （走过的打勾、没走到的空圈），队里看得出断在哪儿。
不另写百分比。哪几条算「经过模型」：填单据那一路（`plan`）与 `export_content_as`（`MODEL_FNS`）。

纯数据、零 Qt（界面在 `ui/widgets/convert_queue.py`，摆哪一行由页面交给它）。

2026-10-27 从 `activity/format_queue.py` 挪到这里（网页版第 5 期：网页版整理页的队列用同一份），
`activity/format_queue.py` 只剩转引。
"""

from __future__ import annotations

from dataclasses import dataclass, field

QUEUED = "queued"
RUNNING = "running"
AWAITING = "awaiting"
DONE = "done"
FAILED = "failed"
STOPPED = "stopped"

#: 还没完的那几种（排队中 / 在转 / 待补）：去重、退出时问一句都看它
OPEN_STATES = (QUEUED, RUNNING, AWAITING)

STEP_READ = "读原件"
STEP_FILL = "填表"
STEP_WRITE = "出文件"
MODEL_STEPS = (STEP_READ, STEP_FILL, STEP_WRITE)
PLAIN_STEPS = (STEP_READ, STEP_WRITE)

#: bll 读完原件那一刻报的进度里都带这几个字（`any_export`：「已读出文件内容：…」，
#: `final_sheet`：「已读出「原始表」：…」）。经过模型的那几条，看见它就算走到了「填表」
READ_DONE_MARK = "已读出"

#: 走 `_ExportWorker` 的出口里，哪几个会去问模型（名字认，不 import bll——这个模块零依赖）
MODEL_FNS = ("export_content_as",)

#: 转完了的留几条在队里（再多就把最早转完的那几条拿掉；没转完的一条不拿）
KEEP_FINISHED = 30


def steps_for(kind: str, fn=None) -> tuple:
    """这一条任务有几步（判据只此一处）。"""
    if kind == "plan":
        return MODEL_STEPS
    if kind == "export" and getattr(fn, "__name__", "") in MODEL_FNS:
        return MODEL_STEPS
    return PLAIN_STEPS


@dataclass(eq=False)
class ConvertJob:
    """一条转换任务。`params` 是开跑要用的全部东西（排队那一刻定下来的），开跑时一律读它、不读页面。"""

    seq: int
    kind: str                         # export / dxf / plan / sheet / takeoff / table
    name: str                         # 来源文件名 + 目标 / 版式（显示用）
    label: str                        # 右栏「格式」那一列的名字
    params: dict = field(default_factory=dict)
    steps: tuple = PLAIN_STEPS
    #: 对照窗用：[(原件路径, 显示名)]（原件，不是转正 / 选页的副本）与临时信息的原文
    sources: list = field(default_factory=list)
    notes: str = ""
    signature: tuple = ()
    state: str = QUEUED
    step: int = 0
    said: str = ""
    products: list = field(default_factory=list)
    #: 排队那一刻页面上什么都没在转、也没有排着的（`_pop_now` 看它）
    solo: bool = False
    #: 线程交回结果没有（收尾那一刻没交回 = 线程出了岔子）
    got_result: bool = False
    stop_requested: bool = False
    #: 填单据那一路：填好的单据（一份或一串）与线程交回的那一句；待补几格
    plan: object = None
    why: str = ""
    asks: int = 0
    #: 等人的那一条状态那一格另写的字（空 = 「待补 N 格」）
    wait_text: str = ""
    #: 跑这一条的那条线程（页面收尾时认「是不是它」；同步跑完的那几种是 None）
    worker: object = field(default=None, repr=False, compare=False)

    # ---------------------------------------------------------------- 状态

    def is_open(self) -> bool:
        return self.state in OPEN_STATES

    def state_text(self) -> str:
        """状态那一格的字（名字 / 数据，不带说明）。"""
        if self.state == AWAITING:
            return self.wait_text or f"待补 {self.asks} 格"
        return {QUEUED: "排队中", RUNNING: "在转", DONE: "转好了", FAILED: "没转成",
                STOPPED: "停下了"}.get(self.state, "")

    def start(self) -> None:
        self.state = RUNNING
        self.step = 0

    def note_progress(self, text) -> bool:
        """一句进度来了：读完原件那一句把经过模型的任务推到「填表」。变了返回 True。"""
        if (self.state == RUNNING and len(self.steps) == 3 and self.step == 0
                and READ_DONE_MARK in str(text or "")):
            self.step = 1
            return True
        return False

    def got(self, ok: bool) -> None:
        """线程交回结果了。交回来的是能落的东西（文件写好了 / 单据填好了）= 走到「出文件」那一步；
        没成的停在它没成的那一步（队里看得出走到哪儿断的）。"""
        self.got_result = True
        if ok:
            self.step = len(self.steps) - 1

    def await_answers(self, asks: int, text: str = "") -> None:
        """填好了、缺 `asks` 格：等人点这一条补。`text`：状态那一格另写的字（外协单等人确认时写「待确认」，
        2026-11-23）；不给照「待补 N 格」。"""
        self.got(True)
        self.state = AWAITING
        self.asks = max(1, int(asks or 0))
        self.wait_text = str(text or "")

    def finish(self, paths, said: str) -> None:
        """收尾：出了文件 = 转好了；没出、人按过停止 = 停下了；别的 = 没转成（`said` 是原因）。"""
        self.products = [str(p) for p in (paths or []) if p]
        self.said = str(said or "")
        if self.products:
            self.state = DONE
            self.step = len(self.steps)
        elif self.stop_requested:
            self.state = STOPPED
        else:
            self.state = FAILED

    def marks(self) -> list[tuple[str, str]]:
        """每一步怎么画：[(步骤名, "done" / "now" / "todo")]。排队中的一条不画步骤（空列表）。"""
        if self.state == QUEUED:
            return []
        out = []
        for i, name in enumerate(self.steps):
            if self.state == DONE or i < self.step:
                out.append((name, "done"))
            elif i == self.step and self.state == RUNNING:
                out.append((name, "now"))
            else:
                out.append((name, "todo"))
        return out


def prune_finished(jobs: list, keep: int = KEEP_FINISHED) -> list:
    """转完了的超过 `keep` 条时，从最早的那几条拿掉。返回拿掉的那几条。"""
    done = [j for j in jobs if not j.is_open()]
    extra = len(done) - max(0, int(keep))
    if extra <= 0:
        return []
    gone = done[:extra]
    for job in gone:
        jobs.remove(job)
    return gone


def simple_value(value):
    """把一个参数值折成能比的样子（去重签名用）：字串数字原样，列表字典逐项，料单表按每一格的原文。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return tuple(simple_value(v) for v in value)
    if isinstance(value, dict):
        return tuple(sorted((str(k), simple_value(v)) for k, v in value.items()))
    rows = getattr(value, "detail_rows", None)
    if rows is not None:
        try:
            return tuple((bool(getattr(r, "selected", False)),
                          tuple(sorted((str(k), str(getattr(c, "raw", "")))
                                       for k, c in (getattr(r, "cells", {}) or {}).items())))
                         for r in rows)
        except Exception:  # noqa: BLE001 - 折不出就按类型名比（比不上就当不一样）
            return type(value).__name__ + str(id(value))
    return type(value).__name__ + str(id(value))
