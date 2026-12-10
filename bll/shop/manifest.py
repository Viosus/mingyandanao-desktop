"""任务单一版的清单长什么样、怎么读（2026-12-02）。

清单（`shop_revs.manifest_json`）由发布那一步写（`publish.py`），三端与服务端校验都照这里读——结构只在这一处说::

    {
      "v": 1,
      "task": {"task_no", "order_no", "customer", "project", "product", "delivery_date", "packaging", "quality", "source"},
      "flow": [{"name": "切割", "color": "#D4380D"}, …, {"name": "排单", "color": "#1F1F1F"}],
      "pages": [{"key": 页键, "sha": 页图的 sha256, "w": 页宽（点）, "h": 页高（点）, "px": [图宽, 图高]}, …],
      "rows": [{"key": 行键, "seq": 订序, "glass_no", "w", "h", "qty", "cards": [卡号…], "card_text", "refs": [图号…],
                "page": 在第几页（pages 的下标）, "y0", "y1"（这一行在页上的上下沿，点）,
                "cells": {工序: [x0, y0, x1, y1]}（每道工序的勾单格，点）,
                "dwg": [x0, y0, x1, y1] | null（「图」那一格；点它跳到对上的图纸页）,
                "drawings": [图纸页键…], "sig": 这一行内容的指纹}, …],
      "drawings": [{"key": 页键, "sha", "w", "h", "px", "title": 图号 图名, "file_id", "page": 来源文件第几页,
                    "how": 怎么对上的, "pending": 是否还等排单的人点过}, …],
      "no_drawing": 排单的人标了「这张没有图」,
      "changed": [行键…]（和上一版比，新出现或内容变了的行）, "head_changed": 抬头几格变没变, "head_sig": 抬头的指纹,
      "cloud": 这一版的页图传上云了没有（单机没配云存储时是 false）,
      "synced_at": "2026-12-02 10:30:00",
      "src": 归一之后的任务单（`ShopTask.to_dict()`）——只留在库里给排单人的电脑重新对图用，**不交给任何客户端**
    }

- 页图一律按 `sha` 取（内容寻址）；同一个页键在不同版本里可能是不同的图（文字变了格子没动）。
- `pending` 的图纸页只给排单的人看；工人拿到的清单里没有它们（`for_viewer`）。
- `src` 永远不出库以外（`for_viewer` 一律拿掉）：客户端只要页图与几何。
- 坐标单位是点（1/72 英寸），原点左上；笔迹存的是分点（`ink.SCALE`）。

纯 bll，只 import 标准库。
"""

from __future__ import annotations

VERSION = 1

#: 图纸是怎么对到这一行 / 这张任务单上的
HOW_PIN = "pin"                 # 排单的人指定的
HOW_REF = "ref"                 # 行上的图号 = 图框图号，只对上一张
HOW_REF_MANY = "ref-many"       # 同上，但对上好几张
HOW_GLASS = "glass"             # 楼层编号 = 图上玻璃编号
HOW_PDF = "pdf"                 # PDF 图纸上按页找到的
HOW_ALL = "all"                 # 排单的人点了「这一单的图纸全给每张任务单」
HOW_SCAN = "scan"               # 扫描件 / 照片样的图纸：图签上认出来的图号对上（`scan_refs`，恒等排单的人核过）
HOW_ZH = {HOW_PIN: "排单的人指定", HOW_REF: "图号对上", HOW_REF_MANY: "图号对上几张", HOW_GLASS: "编号对上",
          HOW_PDF: "图纸上找到", HOW_ALL: "整单的图纸", HOW_SCAN: "图签上认出"}
#: 不用排单的人点过就给工人的那几种
AUTO_RELEASE = (HOW_PIN, HOW_REF, HOW_ALL)


def rows(manifest: dict) -> list:
    got = (manifest or {}).get("rows")
    return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []


def row_keys(manifest: dict) -> set:
    return {str(r.get("key") or "") for r in rows(manifest)} - {""}


def row_of(manifest: dict, row_key: str):
    for row in rows(manifest):
        if str(row.get("key") or "") == str(row_key):
            return row
    return None


def _pages(manifest: dict, name: str) -> list:
    got = (manifest or {}).get(name)
    return [p for p in got if isinstance(p, dict)] if isinstance(got, list) else []


def page_sizes(manifest: dict, *, planner: bool = True) -> dict:
    """能写字的页：{页键: (宽点, 高点)}。任务单页全算；图纸页里还等排单的人点过的，只有排单的人算。"""
    out: dict = {}
    for page in _pages(manifest, "pages"):
        out[str(page.get("key") or "")] = (float(page.get("w") or 0), float(page.get("h") or 0))
    for page in _pages(manifest, "drawings"):
        if planner or not page.get("pending"):
            out[str(page.get("key") or "")] = (float(page.get("w") or 0), float(page.get("h") or 0))
    out.pop("", None)
    return out


def shas(manifest: dict, *, planner: bool = True) -> set:
    """这一版用到的页图（按 sha）。取页图时先看它在不在这里面——不在的不给。"""
    out = {str(p.get("sha") or "") for p in _pages(manifest, "pages")}
    out |= {str(p.get("sha") or "") for p in _pages(manifest, "drawings") if planner or not p.get("pending")}
    out.discard("")
    return out


def for_viewer(manifest: dict, *, planner: bool) -> dict:
    """交给这个人的清单：排单的人拿整份；工人拿到的没有还等点过的图纸页（行上指向它们的也拿掉）。
    归一的源数据（`src`）谁都不给。"""
    out = dict(manifest or {})
    out.pop("src", None)
    if planner or not manifest:
        return out
    hidden = {str(p.get("key") or "") for p in _pages(manifest, "drawings") if p.get("pending")}
    out["drawings"] = [p for p in _pages(manifest, "drawings") if not p.get("pending")]
    slim = []
    for row in rows(manifest):
        row = dict(row)
        row["drawings"] = [k for k in (row.get("drawings") or []) if str(k) not in hidden]
        slim.append(row)
    out["rows"] = slim
    return out


def find_card(manifest: dict, card: str):
    """这张任务单里哪一行带着这张流程卡；没有回 None。"""
    card = str(card or "").strip()
    if not card:
        return None
    for row in rows(manifest):
        cards = [str(c) for c in (row.get("cards") or [])]
        if card in cards or (card.isdigit() and any(c.isdigit() and int(c) == int(card) for c in cards)):
            return row
    return None
