"""扫一张图纸，把「这张图里出现了什么、其中哪些还没教过系统」算出来。

这就是第 16 条真正的缺口：图**读得出来**（真实图 01 读出 1936 条文字、48 个图号、
42 个图层），但 28+ 个绘图室私有图层名没人知道是什么意思。survey 把图里的
图层名/负色号逐个对一遍读图词典（read_hints），没见过的列成「未知项」清单，
人在格式页一条条给含义——**系统绝不猜**（铁律 3）。

产物 `SurveyItem` 直接喂格式页「读图纠错」子页的未知项列表。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.readhints.library import list_hints


@dataclass
class SurveyItem:
    """图里出现的一个约定（图层/颜色），以及库里认不认识它。"""

    hint_type: str            # layer / color
    pattern: str              # 图层名原文，或颜色号字符串
    count: int = 0            # 这张图里挂了多少实体
    known: bool = False       # 词典里有没有（含 pending）
    meaning: str = ""         # 已确认的含义（没有就空串,不编）
    note: str = ""            # 附注（如「负色号=图层被关闭」）


@dataclass
class SurveyResult:
    source_file: str = ""
    items: list[SurveyItem] = field(default_factory=list)
    note: str = ""

    @property
    def unknown(self) -> list[SurveyItem]:
        return [i for i in self.items if not i.known]


def survey_dxf(conn: sqlite3.Connection, path: str | Path) -> SurveyResult:
    """读一张 DXF，把图层与负色号对一遍词典。DWG 要先转 DXF（CAD 通道的事）。

    读不了就把原因写进 note 返回——survey 是辅助工具，不抛栈（铁律 6）。
    """
    p = Path(str(path))
    result = SurveyResult(source_file=str(p))
    if not p.is_file():
        result.note = f"找不到文件:{p}"
        return result
    if p.suffix.lower() != ".dxf":
        result.note = (f"{p.suffix} 还不能直接分析——DWG 请先用 CAD 另存为 DXF"
                       "(或经 CAD 通道转换),再来扫这份转换产物。")
        return result

    try:
        import ezdxf

        doc = ezdxf.readfile(str(p))
    except Exception:  # noqa: BLE001 - 坏文件如实说
        result.note = "这个文件读不出来,可能不是有效的 DXF。"
        return result

    # 词典现状：pattern → (是否在库, 已确认含义)
    known: dict[tuple[str, str], tuple[bool, str]] = {}
    for h in list_hints(conn, limit=10000):
        meaning = h["meaning"] if h["status"] == "confirmed" else ""
        known[(h["hint_type"], h["pattern"])] = (True, meaning)

    # 每层挂了多少实体（挂得多的层排前面——那才是要紧的层）
    per_layer: dict[str, int] = {}
    for entity in doc.modelspace():
        layer = str(entity.dxf.layer) if entity.dxf.hasattr("layer") else "0"
        per_layer[layer] = per_layer.get(layer, 0) + 1

    for layer in doc.layers:
        name = str(layer.dxf.name)
        in_lib, meaning = known.get(("layer", name), (False, ""))
        item = SurveyItem(hint_type="layer", pattern=name,
                          count=per_layer.get(name, 0),
                          known=in_lib, meaning=meaning)
        color = int(getattr(layer.dxf, "color", 7) or 7)
        if color < 0:
            # 负色号 = 图层被关闭。这不是猜测,是 DXF 规范里的表示法。
            item.note = "负色号:这个图层在原图里是关闭的(通常不参与出图)"
        result.items.append(item)

    # 挂实体多的排前面，未知的排最前
    result.items.sort(key=lambda i: (i.known, -i.count))
    n_unknown = len(result.unknown)
    if n_unknown:
        result.note = (f"这张图有 {len(result.items)} 个图层,其中 {n_unknown} 个"
                       "还没教过系统是什么意思——逐条给出含义后,AI 读图才知道"
                       "哪些层是玻璃、哪些是辅助线。")
    else:
        result.note = f"这张图的 {len(result.items)} 个图层词典里都认识。"
    return result


def record_survey(conn: sqlite3.Connection, result: SurveyResult, *,
                  source_ref: str = "") -> str:
    """把 survey 发现的未知项批量记成 pending（没有含义,等人填）。"""
    from bll.readhints.library import add_hint

    added = 0
    for item in result.unknown:
        created, _said = add_hint(
            conn, item.hint_type, item.pattern, "",
            scope=Path(result.source_file).name,
            status="pending",
            source_ref=source_ref or f"survey:{Path(result.source_file).name}")
        if created:
            added += 1
    if not added:
        return "没有新的未知项(都已在词典里)。"
    return f"已把 {added} 个未知项记成待确认,请逐条填上含义。"
