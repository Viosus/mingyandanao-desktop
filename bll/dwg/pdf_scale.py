"""矢量 PDF 图纸的比例：1 个 PDF 点等于多少毫米（2026-09-14）。

为什么单独一个模块、为什么第一版只认图上的比例注记
--------------------------------------------------
比例错了玻璃就切错，而玻璃是定制品，切错整片报废——这是这条功能链里唯一会害人的一格，
所以它的判据必须能说清「凭什么」。

2026-09-14 拿两份真实 DWG 复刻了 6 份「CAD 打印出来的 PDF」（1:5/A4、旋转 90 度、1:10/A3、
缩印、SHX 文字转几何、1:200/A2）逐条试过三类办法：

- **图上的比例注记**：真实加工图 59 个 A4 图框，图签属性「比例」**59/59 都写着 1:5**，
  与图框块的插入缩放 5.0 严格吻合；页面上 `1:5` 唯一，换算 `mm_per_pt = 5 × 25.4/72
  = 1.763889`，与真值**误差 0.0000%**。← 第一版只做这条。
- **实测法**（拿标注数字去量那条尺寸线）：在这类图纸上**根本不成立**。59 张 A4 里
  **28 张**的纯数字标注不足 3 个、**3 张一个都没有**——因为 `01-玻璃加工图` 是参数化模板图，
  1327 条标注里 118 条的文字就是字面的「高度（H）」「宽度（W）」，玻璃的真实宽高不是数字。
  而且它有两种会给出**高置信错误答案**的陷阱：① 合并共线线段会把尺寸链并成一条，
  产出离散度 0.000% 却错 91% 的答案（重复不等于共识）；② 只按「文字离哪根线近」配对，
  会自洽地给出错 4.75 倍的答案。第二版要做必须先把这两条堵死。
**2026-09-15 补的一条（发 0.6.7 前审出来的）**：认出「像比例的两个数」还不够，
还得判它**是不是真的一个比例**——图签里的图号、日期、时间会被同一条正则抓进来。
实测 `图号 T6-01/5` 抓成「01/5」，算出的 mm_per_pt 与真实 1:5 **一模一样**，
图若实为 1:10 就按一半尺寸切；`打印时间 10:30`、`制图 2026/09/14` 同理。
判据落在 `is_scale_pair`（前导零、必须有一侧是 1），那里写了为什么；
`bll/dwg/sheets.py` 认图签比例时用的是**同一个函数**——这条判断只该有一份。
**注意 `/` 是有意留着的**——图上确有写 `1/100`，`tests/test_pdf_to_cad.py` 早就锁了它；
靠「前导零」而不是靠「禁掉斜杠」来挡图号，两者安全性相同但不误伤真写法。

- **拿料单宽高去凑外框**：真实加工图上错 2.2～10.5 倍（59 张图幅共用一个 783.2×441.8
  的占位轮廓），直接否掉。

口径（与 `sketch_vector` / `raster_underlay` 的「比例不猜」同一条，只是证据更硬）
--------------------------------------------------------------------------------
- **找不到就不给数**（`mm_per_pt=None`），产物退回「1 单位 = 1 点」并在说明里让人自己缩放。
- **找到也不静默采用**：`needs_confirm=True`，调用方有义务把这个数与依据回显给人点头
  （铁律 2：数字不由 AI 静默落地）。
- **页面上出现多个不一样的比例就一个都不给**，把见到的都摆出来让人选（铁律 3：不猜）。

零 Qt、不读库、不联网（铁律 9）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

#: 图纸上的比例写法：1:5、1：50、1/100 都认（全角冒号真实存在）
_RATIO_RE = re.compile(r"(?<![\d.])(\d{1,4})\s*[:：/]\s*(\d{1,5})(?![\d.])")
#: 一个 PDF 点等于多少毫米（纸面上）
_MM_PER_PT = 25.4 / 72.0

_DEFAULTS: dict = {
    "max_denominator": 5000,      # 比 1:5000 还大的当成不是比例（多半是日期/编号）
    "min_denominator": 1,
}


@dataclass
class ScaleFinding:
    """比例判定结果。`say` 可以直接上界面（铁律 6）。"""

    mm_per_pt: float | None = None
    source: str = "none"          # note | conflict | none
    note_text: str = ""           # 采用的那个注记原文，如 "1:5"
    candidates: list = field(default_factory=list)   # [(原文, mm_per_pt, 出现次数)]
    needs_confirm: bool = False
    say: str = ""

    @property
    def found(self) -> bool:
        return self.mm_per_pt is not None


def load_params(overrides: dict | None = None) -> dict:
    params = dict(_DEFAULTS)
    try:
        from bll.config import load_dwg_config

        cfg = (load_dwg_config() or {}).get("pdf_scale")
    except Exception:                       # noqa: BLE001
        cfg = None
    for src in ((cfg if isinstance(cfg, dict) else {}), (overrides or {})):
        for key, value in src.items():
            if key not in _DEFAULTS:
                continue
            try:
                params[key] = type(_DEFAULTS[key])(value)
            except (TypeError, ValueError):
                continue
    return params


def is_scale_pair(a: str, b: str) -> bool:
    """这一对数字看着像不像一个**制图比例**（2026-09-15 审出来的两条）。

    `_RATIO_RE` 连 `/` 一起认（图上确有写 `1/100` 的，测试锁着），于是图签里的
    图号、日期、时间都会被它抓成「比例」。实测三例，后果一个比一个重：

        ['图号 T6-01/5', '材质 6mm']   → 「01/5」  mm_per_pt=1.763889
        ['打印时间 10:30', 'A3']        → 「10:30」 mm_per_pt=1.058333
        ['制图 2026/09/14']             → 「2026/09」mm_per_pt=0.001567

    **第一例最凶**：`T6-01/5` 这种图号后缀算出来的数与真实 1:5 **一模一样**，
    界面上那句「图上写着比例 01/5」只有盯着看的人才分得出它不是 `1:5`——
    要是那张图真实是 1:10，玻璃就按一半尺寸切出去了。
    （另外图签里只要有 `yyyy/mm/dd`，就会和真比例一起判成「冲突」而拒绝出数。）

    两条判据，都只会让它**更容易判成「找不到比例」**——而那条路是安全的
    （明说不给数、退回 1 单位 = 1 点、让人在 CAD 里自己缩放）：

    一、**任一侧带前导零就不是比例**。制图比例没人写 `01`，而图号后缀、月份、
       分钟天天带前导零。这一条单独就挡掉了 `01/5` 与 `2026/09`。
    二、**必须有一侧是 1**。真实制图比例就是 1:N 或 N:1（本仓实测那 59 个图框
       59/59 都是 1:5）；`10:30` 这类两侧都不是 1 的，是时间不是比例。
       代价是 `2:3` 这种非标准比例也会被拒——但拒了只是退回手工缩放，
       认错了是切错玻璃，两者不对等。

    这两条不是可调参数，是「什么算一个制图比例」这件事实，所以不进 config
    （同 `bll/clock.py` 的 `FACTORY_OFFSET_HOURS`）。
    """
    if (len(a) > 1 and a[0] == "0") or (len(b) > 1 and b[0] == "0"):
        return False
    return a == "1" or b == "1"


def mm_per_pt_of(numerator: float, denominator: float) -> float:
    """比例 N:M → 1 点等于多少毫米。1:5 → 5 × 25.4/72 = 1.763889。"""
    return (float(denominator) / float(numerator)) * _MM_PER_PT


def recover_scale(pdf_path: str | Path, *, page_no: int = 1,
                  params: dict | None = None, page=None) -> ScaleFinding:
    """从图上的比例注记恢复比例。`page` 可传已经读好的 `pdf_vector.PdfPage` 省一次解析。"""
    cfg = load_params(params)
    if page is None:
        from bll.dwg import pdf_vector

        page = pdf_vector.read_page(pdf_path, page_no=page_no)
        if page.error:
            return ScaleFinding(say=page.error)
    return scale_from_texts([t.text for t in page.texts], cfg=cfg)


def scale_from_texts(texts, *, cfg: dict | None = None) -> ScaleFinding:
    """一堆图上的文字 → 比例。抽出来单独测，`recover_scale` 只是它的取数外壳。"""
    cfg = cfg or load_params()
    seen: dict = {}
    for raw_text in texts or []:
        for m in _RATIO_RE.finditer(str(raw_text or "")):
            raw_a, raw_b = m.group(1), m.group(2)
            num, den = int(raw_a), int(raw_b)
            if num <= 0 or den < cfg["min_denominator"] or den > cfg["max_denominator"]:
                continue
            if not is_scale_pair(raw_a, raw_b):
                continue                    # 图号 / 日期 / 时间，不是比例（见 is_scale_pair）
            key = (num, den)
            hit = seen.setdefault(key, {"text": m.group(0).strip(), "n": 0})
            hit["n"] += 1
    if not seen:
        return ScaleFinding(
            source="none",
            say="图上没找到比例注记（1:5 这样的写法），没法定比例——"
                "转出来的 DXF 里 1 个图形单位 = 1 个 PDF 点，请在 CAD 里按一段已知尺寸缩放。")

    cands = sorted(((v["text"], mm_per_pt_of(k[0], k[1]), v["n"]) for k, v in seen.items()),
                   key=lambda c: -c[2])
    if len(seen) > 1:
        listed = "、".join(f"{t}（出现 {n} 次）" for t, _mm, n in cands[:5])
        return ScaleFinding(
            source="conflict", candidates=cands,
            say=f"图上有 {len(seen)} 个不一样的比例注记：{listed}。"
                "不替你挑——请自己确认这张图该按哪个比例，或者先不定比例直接转。")

    text, mm, n = cands[0]
    return ScaleFinding(
        mm_per_pt=mm, source="note", note_text=text, candidates=cands, needs_confirm=True,
        say=f"图上写着比例 {text}（出现 {n} 次），按它算 1 个 PDF 点 = {mm:.6f} mm。"
            "这个数是从图上读来的、没有第二个来源印证，请核对无误再用。")
