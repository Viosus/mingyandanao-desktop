"""核对跑到哪了：一句「正在<这一步>。已用 X，预计还要约 Y。」，每秒报一次（2026-12-14）。

用户原话（同日，核对员试点之后）：「如果是长时间任务要告诉用户核对实时进度和预估时间，起码透明化流程让用户知道工作是否在进行。」
在此之前核对页从开跑到出报告只有一句不会动的「正在读这些文件并逐项比对……」和一个转圈；核对员（`bll/check/agent.py`）
一查就是一到五分钟，人看不出它是在干活还是卡住了。铁律 12 里「AI 当主语的进度」那一条原先不让说过程，这一处是用户点名要回来的
（`docs/claude/拍板/铁律原文.md` 第 12 条下面记着），只限这一句进度：说在做哪一步、做到第几份 / 第几步、已用多久、预计还要多久；
不说「AI 正在」、不说它怎么想的，跑完就换成结果那一句。

谁用：`orchestrate.run_boxes(progress=...)` 建一个 `Tracker`，读文件（`from_files.read_box(on_file=...)`）、
AI 核对的几步（`ai_review.run_ai_check(tracker=...)`）、核对员每一步（`agent.investigate(tracker=...)`）往里报；
电脑版核对页的提示条、网页版核对页底下那一句都只摆它交出来的那一句（两边同一份字）。

预计还要多久（`Tracker.remaining`）：读文件按这一趟已经读完的几份平均多久算剩下的；没读完一份之前、以及初看、规则那几步，
用 2026-12-14 五组真跑量出来的典型值（`_FILE_S` 等，只拿来估时间，不是业务上的限值）；核对员那一段按时间估，不按步数：
没到典型用时（这个程序开着时跑完的几趟的中位数 `_AGENT_SECS`，还没有就 `_AGENT_S`）按典型的减去已用，比典型久了就当
还要再用已经用了的那么久（`_left`），没碰到上限之前起码说「约 1 分钟」；「最多」用它的秒数上限（`check_rules.yaml` 的
`ai_review.agent_max_seconds`）——那个上限是真掐的（`agent.investigate` 到点就收尾），所以说得出口，预计也不会比它长。
起先按「每一步平均多久 × 还剩几步」估，同日烟台那组真跑：第 1 步想了 77 秒、第 2 步 4 秒，预计在「约 4 分钟」「不到
1 分钟」之间来回跳，还在「不到 1 分钟」上停了一分多钟（其实还剩三分钟）——核对员走几步本来就说不准，别退回按步数估。
"""

from __future__ import annotations

import math
import re
import statistics
import sys
import threading
import time
from collections import deque

#: 估时间用的典型值（2026-12-14 五组真跑：读一份文件几秒到二十几秒、初看十几秒到一分钟、核对员一趟 80～320 秒、
#: 一步几秒到一分多钟、一趟 3～8 步）。这一趟量到了就用量到的，这几个只在还没量到时顶上
_FILE_S = 10.0
#: 一份 CAD 图纸画成图（同日量的：2 MB 以下几秒，14 MB 整张一页 62 秒，59 张小图的加工图 124 秒）
_CAD_S = 20.0
#: 叠图比（同日量的：几页对几页两两试配对，每试一对约 0.012 秒；配上的一对逐处比约 1.6 秒——59 对 59 共 123 秒；
#: AI 核对那条还要让看图模型读那几处的字）。不知道几页时按 `_PICTURES_S`
_PAIR_TRY_S = 0.012
_PAIR_CMP_S = 1.6
_PICTURES_S = 10.0
_READ_SPOTS_S = 15.0
_UNDERSTAND_S = 30.0
_RULES_S = 3.0
_AGENT_S = 150.0
#: 核对员那一段没碰到上限之前，「预计还要」起码说这么久（一步想一分多钟的有的是，别说「不到 1 分钟」）
_AGENT_FLOOR_S = 60.0
#: 到点之后收尾那一次（不给工具、不开思考）大约多久
_WRAP_S = 30.0
#: 这个程序开着时跑完的几趟核对员各用了多久（秒）
_AGENT_SECS: deque = deque(maxlen=20)

#: 各步的说法（电脑版、网页版同一份）
STEP_CAD = "把「{name}」画成图"
STEP_PICTURES = "把两张图纸叠起来逐处比"
STEP_UNDERSTAND = "认这几份文件"
STEP_RULES = "按规则核"
AGENT_FIRST = "通读这几份文件和程序报的问题"
AGENT_NEXT = "定下一步查哪儿"
STEP_WRAP = "写结论"
#: `to_pdf` 排版时报的那一句里的「第 i / n 页」
_PAGE_OF = re.compile(r"第 \d+ / \d+ 页")

_WHERE = {("左", "上"): "左上角", ("中", "上"): "上方", ("右", "上"): "右上角",
          ("左", "中"): "左侧", ("中", "中"): "中间", ("右", "中"): "右侧",
          ("左", "下"): "左下角", ("中", "下"): "下方", ("右", "下"): "右下角"}


class Tracker:
    """一趟核对的进度。`sink(一句话)` 在报的那一刻和之后每 `tick_s` 秒各调一次（在后台线程里调；
    电脑版接的是工作线程的信号，跨线程排队交给界面线程）。`tick_s=0` 不起线程（用例里直接问 `line()`）。
    用完一定 `close()`（等那个线程停下，工作线程退出之前它就停了）。"""

    def __init__(self, sink, *, ai: bool = False, agent: bool = False, agent_cap_s: float = 300.0,
                 tick_s: float = 1.0, now=time.monotonic) -> None:
        self._sink = sink
        self._now = now
        self.t0 = now()
        self.ai = bool(ai)
        self.agent = bool(agent)
        self.cap = max(0.0, float(agent_cap_s or 0))
        self.phase = "read"
        self.text = "读文件"
        self.files_total = 0
        self.files_done = 0
        self._file_t = None
        self._file_secs: list[float] = []
        self._phase_t = self.t0
        self.agent_t0 = None
        #: CAD 画成图：这一份之后还有几份要画、画完的几份各用了多久、这一份排版到第几页
        #: （(第几页, 一共几页, 排第 2 页那一刻)——第 1 页要把整张图录一遍，慢得多，不拿它算每页多久）
        self._cad_after = 0
        self._cad_t = None
        self._cad_secs: list[float] = []
        self._cad_pg = None
        #: 叠图比要多久（`pictures(各框几页)` 给了才有）
        self._pic_s = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        if sink is not None and tick_s:
            self._thread = threading.Thread(target=self._beat, args=(float(tick_s),), daemon=True,
                                            name="check-progress")
            self._thread.start()

    # -------------------------------------------------- 往里报
    def files(self, total: int) -> None:
        with self._lock:
            self.files_total = max(0, int(total))

    def file(self, name: str) -> None:
        """开始读下一份。"""
        with self._lock:
            t = self._now()
            if self._file_t is not None:
                self._file_secs.append(t - self._file_t)
                self.files_done += 1
            self._file_t = t
            n = max(self.files_total, self.files_done + 1)
            self.text = f"读第 {self.files_done + 1} / {n} 份「{name}」"
        self.emit()

    def step(self, phase: str, text: str) -> None:
        """换到下一步：cad 把 CAD 画成图 / pictures 叠图比 / understand 认文件 / rules 按规则核 / agent 细查 / wrap 写结论。"""
        with self._lock:
            t = self._now()
            if self.phase == "read" and self._file_t is not None:
                self._file_secs.append(t - self._file_t)
                self.files_done += 1
                self._file_t = None
            if phase == "agent" and self.agent_t0 is None:
                self.agent_t0 = t
            self.phase = phase
            self.text = text
            self._phase_t = t
        self.emit()

    def agent_round(self, k: int, text: str) -> None:
        """核对员第 k 步开始（问模型那一下）。"""
        with self._lock:
            t = self._now()
            if self.agent_t0 is None:
                self.agent_t0 = t
            self.phase = "agent"
            self.text = f"细查第 {k} 步：{text}"
        self.emit()

    def agent_tool(self, k: int, text: str) -> None:
        with self._lock:
            self.text = f"细查第 {k} 步：{text}"
        self.emit()

    def pictures(self, pages) -> None:
        """几个有图的框各有几页要叠起来比（`picture_diff.page_counts`）：照它估叠图比那一段要多久。"""
        with self._lock:
            self._pic_s = _pictures_s(pages, self.ai)

    def cad_file(self, name: str, k: int, n: int) -> None:
        """开始把第 k / n 份 CAD 图纸「name」画成图。"""
        with self._lock:
            t = self._now()
            if self.phase == "cad" and self._cad_t is not None:
                self._cad_secs.append(t - self._cad_t)
            self._cad_t = t
            self._cad_after = max(0, int(n) - int(k))
            self._cad_pg = None
        self.step("cad", STEP_CAD.format(name=name))

    def cad_page(self, name: str, said: str) -> None:
        """画「name」时 `to_pdf` 报的那一句（「正在排版：第 i / n 页……」）：把第几页接在这一步后面，记下排到哪了。别的话不接。"""
        m = _PAGE_OF.search(str(said or ""))
        if m is None:
            return
        i, n = (int(x) for x in re.findall(r"\d+", m.group(0))[:2])
        with self._lock:
            t = self._now()
            ref = None                               # (从第几页起算, 那一刻)：第 2 页以后第一次听到的那一页
            if self._cad_pg is not None and self._cad_pg[1] == n:
                ref = self._cad_pg[2]
            if ref is None and i >= 2:
                ref = (i, t)
            self._cad_pg = (i, n, ref)
            self.text = STEP_CAD.format(name=name) + "，" + m.group(0)
        self.emit()

    def _cad_left(self, t: float, in_phase: float) -> float:
        """这一份 CAD 还要画多久：排过两页以上，按第 2 页起每页多久乘还剩几页（第 1 页要把整张图录一遍，慢得多，不算）；
        之前按典型值（比典型久了当还要这么久）。"""
        pg = self._cad_pg
        if pg is not None and pg[2] is not None and pg[0] > pg[2][0]:
            i, n, (i0, t0) = pg
            per = (t - t0) / float(i - i0)
            return max(3.0, per * (n - i + 1))
        return _left(_CAD_S, in_phase, 5.0)

    def close(self, *, finished: bool = True) -> None:
        """停那个每秒报一次的线程；核对员这一趟跑完了的（`finished`：不是半路被请停的），记下它用了多久（往后估时间用）。"""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        with self._lock:
            if finished and self.agent_t0 is not None and self.phase in ("agent", "wrap"):
                _AGENT_SECS.append(self._now() - self.agent_t0)

    # -------------------------------------------------- 说出来
    def emit(self) -> None:
        if self._sink is None or self._stop.is_set():
            return
        try:
            self._sink(self.line())
        except Exception as exc:  # noqa: BLE001 - 报进度出错不该拖垮核对
            print(f"[check_progress] 报进度出错: {exc!r}", file=sys.stderr, flush=True)

    def _beat(self, tick_s: float) -> None:
        while not self._stop.wait(tick_s):
            self.emit()

    def line(self) -> str:
        with self._lock:
            used = self._now() - self.t0
            eta = self.remaining()
            text = self.text
        out = f"正在{text}。已用 {_span(used)}"
        if eta is not None:
            est, most = eta
            out += f"，预计还要{_about(est)}"
            if most is not None and most - est >= 60:
                out += f"，最多 {_minutes_up(most)} 分钟"
        return out + "。"

    def remaining(self):
        """(预计还要几秒, 最多还要几秒 | None)；估不出回 None。"""
        t = self._now()
        in_phase = t - self._phase_t
        pre = 0.0
        if self.phase == "read":
            per = statistics.mean(self._file_secs) if self._file_secs else _FILE_S
            left = max(0, self.files_total - self.files_done)
            if self._file_t is not None and left:
                pre += max(0.0, per - (t - self._file_t)) + per * (left - 1)
            else:
                pre += per * left
            if self.ai:
                pre += _UNDERSTAND_S
            pre += _RULES_S
        elif self.phase == "cad":
            this = self._cad_left(t, in_phase)
            # 后面还要画的几份：按画完的那几份平均多久；一份都没画完就当跟这一份一样（多半是同一张图的两版）
            each = statistics.mean(self._cad_secs) if self._cad_secs else in_phase + this
            # 画完了还要叠起来比：几页还没数过，就当两边都是这一份这么多页
            pics = self._pic_s
            if pics is None and self._cad_pg is not None:
                pics = _pictures_s([self._cad_pg[1]] * 2, self.ai)
            pre += (this + self._cad_after * each + (pics or 0.0)
                    + (_UNDERSTAND_S if self.ai else 0.0) + _RULES_S)
        elif self.phase == "pictures":
            pre += (_left(self._pic_s or _PICTURES_S, in_phase, 5.0)
                    + (_UNDERSTAND_S if self.ai else 0.0) + _RULES_S)
        elif self.phase == "understand":
            pre += _left(_UNDERSTAND_S, in_phase, 5.0) + _RULES_S
        elif self.phase == "rules":
            pre += _left(_RULES_S, in_phase, 1.0)
        if not (self.ai and self.agent):
            return pre, None
        typical = min(statistics.median(_AGENT_SECS) if _AGENT_SECS else _AGENT_S, self.cap + _WRAP_S)
        if self.phase in ("agent", "wrap"):
            a_used = t - (self.agent_t0 if self.agent_t0 is not None else t)
            most = max(5.0, self.cap - a_used) + _WRAP_S
            if self.phase == "wrap":             # 收尾那一次不归秒数上限管：不说「最多」
                left = _left(_WRAP_S, in_phase, 5.0)
                return left, left
            return min(_left(typical, a_used, _AGENT_FLOOR_S), most), most
        return pre + typical, pre + self.cap + _WRAP_S


def _pictures_s(pages, ai: bool) -> float:
    """几个框各几页叠起来比大约多久：两两框之间几页对几页都试一遍配对，配上的一对一对逐处比。"""
    got = [int(p) for p in (pages or []) if p]
    if len(got) < 2:
        return 0.0
    s = 0.0
    for i in range(len(got)):
        for j in range(i + 1, len(got)):
            s += got[i] * got[j] * _PAIR_TRY_S + min(got[i], got[j]) * _PAIR_CMP_S
    return s + (_READ_SPOTS_S if ai else 0.0)


def _left(typical: float, used: float, floor: float) -> float:
    """这一段还要多久：没到典型用时按典型的减去已用；比典型久了，就当还要再用已经用了的那么久（别在「不到 1 分钟」上停住）。"""
    return max(typical - used, used, floor)


def _span(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec} 秒" if sec < 60 else f"{sec // 60} 分 {sec % 60} 秒"


def _about(sec: float) -> str:
    if sec < 60:
        return "不到 1 分钟"
    return f"约 {max(1, int(round(sec / 60.0)))} 分钟"


def _minutes_up(sec: float) -> int:
    return max(1, int(math.ceil(sec / 60.0)))


def where_on_page(box) -> str:
    """[左, 上, 右, 下]（0～1）说成「整页 / 大半页 / 左上角 / 下方……」。"""
    if not box:
        return "整页"
    x0, y0, x1, y1 = box
    if (x1 - x0) * (y1 - y0) >= 0.6:
        return "大半页"
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    col = "左" if cx < 0.34 else ("右" if cx > 0.66 else "中")
    row = "上" if cy < 0.34 else ("下" if cy > 0.66 else "中")
    return _WHERE[(col, row)]


def tool_said(name: str, args: dict, name_of, box_of, pages_of=None) -> str:
    """核对员这一步在做什么，一句话（工具名与参数 → 人话）。`name_of(编号)` 回文件名，`box_of(原样的 box)` 回收过的比例框；
    `pages_of(编号)` 回那份一共几页（给了、又不止一页时说看第几页——几十张小图的 CAD 不说页就不知道在看哪张）。"""
    args = args if isinstance(args, dict) else {}
    if name == "look":
        items = [it for it in (args.get("items") or []) if isinstance(it, dict)]
        names = list(dict.fromkeys(name_of(it.get("file")) for it in items))
        names = [n for n in names if n]
        where = where_on_page(box_of(items[0].get("box")) if items else None)
        page = ""
        if items and pages_of is not None and (pages_of(items[0].get("file")) or 0) > 1:
            page = f"第 {_int(items[0].get('page')) or 1} 页"
        piece = page + ("整页" if where == "整页" and not page else ("" if where == "整页" else f"{where}那一块"))
        if len(names) >= 2:
            return "并排看" + "和".join(f"「{n}」" for n in names[:2]) + piece
        if names:
            return f"放大看「{names[0]}」" + piece
        return "放大看图"
    if name == "read":
        n = name_of(args.get("file")) or "文件"
        start = _int(args.get("start")) or 1
        count = _int(args.get("count")) or 60
        sheet = str(args.get("sheet") or "").strip()
        return f"翻看「{n}」" + (f"表「{sheet}」" if sheet else "") + f"第 {start}～{start + max(1, count) - 1} 行"
    if name == "find":
        text = str(args.get("text") or "").strip()[:20]
        n = name_of(args.get("file")) if args.get("file") not in (None, "") else ""
        return (f"在「{n}」里找" if n else "在几份文件里找") + f"「{text}」"
    if name == "calc":
        return "算数"
    return "查"


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


__all__ = ["AGENT_FIRST", "AGENT_NEXT", "STEP_CAD", "STEP_PICTURES", "STEP_RULES", "STEP_UNDERSTAND", "STEP_WRAP",
           "Tracker", "tool_said", "where_on_page"]
