"""照公司的绘图标准画玻璃加工图：参数 + 标准 → DXF（2026-12-02，手画图转绘 CAD）。

用户：「现在需要手画图转绘CAD的功能，绘制的标准我会发给你……以后会有公司需要以其他标准绘制，所以要留一个口子给公司管理。」
不描像素：手画草图由视觉模型读成参数（`bll/dwg/sketch_read`），人在确认窗里对着原图改（`bll/dwg/redraw_review`），
这里只管**确定性地画**——同一份参数、同一份标准，画出来的图逐实体相同。

一条线（都在这个包里）
----------------------
`schemas.sketch.SketchSpec`（参数）＋ `standard`（一家公司的绘图标准）
→ `resolve`（参数解成坐标；缺的数、拼不成的形状进 `problems`，有一条就不画）
→ `annotate`（自动标注） → `views`（排版、片内的字） → `emit`（写成 ezdxf 文档）
→ `verify`（把画出来的读回来，和确认过的参数逐项对；对不上不出文件）。

入口
----
- `build(spec, std)`：解 + 查标准里缺不缺东西，交回 `Built`（`ok` 为假时 `problems` 说为什么画不了）。
- `to_doc(built, info=None)`：内存里的 ezdxf 文档（确认窗的预览、设置页的示例图也用它）。标准里开着图框（`frame.on`，
  2026-12-13 公共格式）时按国标图幅挑比例、套上图框标题栏（`frame.py`），`info` 是标题栏里的图名、图号、日期。
- `write(spec, std, out_path, info=None)`：画、自检、落盘，交回 (路径, 那一句)；画不了 / 自检没过路径是空串。

零 Qt、不读库、不联网。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from bll.dwg.draw import standard
from bll.dwg.draw.resolve import Model, resolve
from bll.dwg.draw.standard import Std
from schemas.sketch import SketchSpec

log = logging.getLogger(__name__)

#: 自检没过时的那一句开头
MISMATCH_HEAD = "画出来的图和确认的参数对不上，没有出文件"


@dataclass
class Built:
    model: Model
    std: dict
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sheet: object = None          # `to_doc` 排出来的版（自检照它数该有什么）

    @property
    def ok(self) -> bool:
        return not self.problems


def build(spec: SketchSpec, std: dict | None) -> Built:
    """参数解成几何，并查这一份标准够不够画这张图。永不抛。"""
    s = Std(std)
    model = resolve(spec, s)
    problems = list(model.problems)
    if not problems:
        problems += standard.lacks(s.d, model.needs)
    if spec.pair is not None and spec.pair.kind == "ab":
        labels = {"A": spec.pair.label_a.v or s.s("notes.label_a"), "B": spec.pair.label_b.v or s.s("notes.label_b")}
        for pane in model.panes:
            pane.label = labels.get(pane.key, "")
    return Built(model, s.d, list(dict.fromkeys(problems)), list(model.notes))


def to_doc(built: Built, info: dict | None = None):
    """画成内存里的 ezdxf 文档。`built.ok` 为假时回 None。`info`：标题栏里的图名、图号、日期（只在带图框时用）。"""
    if not built.ok:
        return None
    s = Std(built.std)
    from bll.dwg.draw import frame

    if frame.wanted(s):
        return frame.framed(built, s, info, _draw)
    return _draw(built, s)


def _draw(built: Built, s: Std):
    """照 `s` 画一遍（不带图框）。"""
    from bll.dwg.draw import emit, views

    doc = emit.new_document(s)
    msp = doc.modelspace()
    sheet = views.arrange(built.model, s)
    built.sheet = sheet
    if getattr(built.model, "bend", None) is not None:
        from bll.dwg.draw import bent

        for view in sheet.views:
            bent.elevation_marks(msp, view, s)
    for view in sheet.views:
        views.draw_pane(doc, msp, view, s, built.model)
    if views.wants_details(built.model):
        from bll.dwg.draw import details

        details.draw(doc, msp, sheet, s, built.model)
    floor = views.draw_notes(msp, sheet, s, built.model)
    views.draw_extras(doc, msp, sheet, s, built.model, floor)
    return doc


def write(spec: SketchSpec, std: dict | None, out_path, info: dict | None = None, marks: list | None = None) -> tuple[str, str]:
    """画一张图存成 DXF。返回 (路径, 那一句)；没画成路径是空串、那一句是原因。永不抛。
    `info`：标题栏里的图名、图号、日期（标准里开着图框时才用）。"""
    built = build(spec, std)
    if not built.ok:
        return "", "；".join(built.problems) + "。"
    try:
        doc = to_doc(built, info)
        from bll.dwg.draw import verify

        bad = verify.check(doc, built) + (verify.agrees(doc, built, marks) if marks else [])
        if bad:
            log.warning("draw：自检没过：%s", bad)
            return "", f"{MISMATCH_HEAD}：{'；'.join(bad[:3])}。"
        target = Path(str(out_path))
        target.parent.mkdir(parents=True, exist_ok=True)
        doc.saveas(str(target))
        crowd = _crowded(doc, built)
    except Exception:  # noqa: BLE001 - 画图这一步自己出错：照实说没画成，细节进日志
        log.exception("draw：画图出错")
        return "", "这张图没画成。"
    said = "；".join(built.notes) + ("。" if built.notes else "")
    if crowd:
        said += "图上" + "；".join(crowd) + "。"
    return str(target), said


def _crowded(doc, built) -> list[str]:
    """出图那一句里说的排版毛病：字叠字、字压孔（`layout_check`，不拦出图）。看不了就不说。"""
    try:
        from bll.dwg.draw import layout_check

        frame_layer = Std(built.std).line("frame")["layer"]
        return layout_check.problems(doc, skip_layers=[frame_layer], kinds=("overlap", "hole"))
    except Exception:  # noqa: BLE001 - 排版检查自己出错不影响出图
        log.exception("draw：排版检查出错")
        return []
