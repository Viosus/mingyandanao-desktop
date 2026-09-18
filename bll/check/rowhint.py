"""把一条发现的出处**精确到行号**（2026-09-16 用户「位置确实要精确到行号」）。

在此之前，位置最细只到「1-玻璃单 · 玻璃编号 BL-503」——要人自己去表里翻。
行号其实算得出来（`locate.find_row_in_xls` 拿工作表名 + 玻璃编号重扫那张表），
只是一直**只在双击的时候**才算，摆在表里的那一列看不见。

为什么单开一个模块
------------------
`bll/check/from_files.py` 与 `cross_box.py` 有两条源码扫描测试锁着——
「按框核对一个字节都不写库」「拖进框自动跑那条路零 AI」。本模块要读磁盘、
而且它调的 `locate.py` 那一头会连库（`page_of_task_sheet`），**所以那两个文件
不许 import 本模块**，调用点在界面的 worker 里（`activity/check_activity._BoxCheckWorker`）。
这与 `locate.py` 自己文件头写的那条约束是同一件事。

四条口径
--------
1. **算不出就不写**（铁律 3）。文件不在本机、工作表名对不上、编号没找到、
   表格读崩——一律留空，界面照旧只说到分表。**绝不编一个行号**：
   行号是拿去让人翻单据的，翻到一行不相干的比没有行号糟得多。
2. **不碰 `where`**。行号落在 `CheckFinding.at_hint` 这个新字段上，
   `where` 一个字符不动——它落库成 `where_text` 是「忽略」功能的持久化签名
   （`bll/check/dismiss.py:36-39`），改文案格式 = 现场已忽略的发现全部复活。
3. **只认得出的形态才查**。出处里必须同时有「料单「<路径>」」「/<分表>/」
   「玻璃编号 X」三样；跨框那种「A　对　B」的合成出处整条跳过——
   一条发现指两个地方，写成一个行号就是说不清（那半件事归「范本框」那一步管）。
4. **有上限、有缓存**。同一个 (路径, 分表, 编号) 只查一次；一次核对最多查
   `max_lookups` 次，超了就不再查（**剩下的留空，不是留个错的**）。
   实测单次 0.004 秒（真实料单 xls，37 行 13 列），一跑十几条发现的开销看不出来。
"""

from __future__ import annotations

import re
from pathlib import Path

#: 出处里那三样：料单「<路径>」/<分表>/玻璃编号 <编号>
#: 与 `bll/check/rules._ml_where` 拼出来的形态对齐（那一头拼，这一头拆）。
_ML_RE = re.compile(r"料单「([^」]+)」/([^/]+)/玻璃编号\s*([^/\s]+)")

#: 跨框比对把两边拼成一条时用的分隔（`cross_box.py:265`）。带它的整条跳过。
_PAIR_SEP = "　对　"

#: 认得出的表格后缀。别的（PDF 任务单、图纸）在按框核对下拿不到行/页——
#: PDF 的页码要查 `task_sheets.page_no`，那是库里的东西，按框核对不连库。
_SHEET_SUFFIXES = (".xls", ".xlsx", ".xlsm")

#: 缺省上限。真值以 `config/check_rules.yaml` 的 `locate.row_hint` 为准；
#: **代码层留同一份**——现场机器的 check_rules.yaml 是装机那天铺的，新增的段读不到。
_DEFAULTS = {"max_lookups": 120, "rescan_max_rows": 5000, "rescan_max_cols": 60}


def params(cfg: dict | None = None) -> dict:
    """现读上限，逐格回落代码层缺省。配置坏了也不许把整次核对拖垮。"""
    out = dict(_DEFAULTS)
    try:
        got = ((cfg or {}).get("locate") or {}).get("row_hint") or {}
        for key in out:
            val = got.get(key)
            if isinstance(val, (int, float)) and val > 0:
                out[key] = int(val)
    except Exception:       # noqa: BLE001 - 配置坏了用缺省，不抛
        pass
    return out


def annotate(findings, *, cfg: dict | None = None) -> dict:
    """给认得出出处的发现补上 `at_hint`（「第 N 行」）。**原地改，返回一份统计。**

    统计里的四个数**单位各不相同，别互相减**（2026-09-16 第一版就栽在这里）：
    `eligible` / `hit` / `capped` / `skipped` 数的是**发现条数**，
    `looked` 数的是**去重后真读了几次盘**。同一个 (路径, 分表, 编号) 会命中多条发现，
    所以 `hit` 完全可能大于 `looked`——第一版拿 `looked - hit` 当「没查到的条数」，
    5 减 6 得 -1，于是「这份文件在本机找不到了」那条真失败**一个字都没说出来**，
    提示条只写「定位到行号 6 条。」。要报的是 `eligible - hit`（铁律 3）。
    """
    p = params(cfg)
    stat = {"eligible": 0, "looked": 0, "hit": 0, "skipped": 0, "capped": 0, "why": {}}
    cache: dict[tuple, tuple] = {}

    for f in findings or []:
        # 跨框发现带着 `at_where`（被查那一侧的半截），用它；没有就用整条 `where`。
        # 整条里含「A　对　B」的一律跳过——一条出处指两个地方，写成一个行号说不清。
        where = str(getattr(f, "at_where", "") or "") or str(getattr(f, "where", "") or "")
        if not where or _PAIR_SEP in where:
            stat["skipped"] += 1
            continue
        m = _ML_RE.search(where)
        if not m:
            stat["skipped"] += 1
            continue
        path, sheet, glass_no = m.group(1), m.group(2).strip(), m.group(3).strip()
        if Path(path).suffix.lower() not in _SHEET_SUFFIXES:
            stat["skipped"] += 1
            continue

        stat["eligible"] += 1
        key = (path, sheet, glass_no)
        if key not in cache:
            if stat["looked"] >= p["max_lookups"]:
                stat["capped"] += 1
                continue
            stat["looked"] += 1
            # 本模块唯一读盘的地方。`find_row_in_xls` 自己兜住所有异常并给中文原因。
            from bll.check.locate import find_row_in_xls

            cache[key] = find_row_in_xls(path, sheet, glass_no,
                                         max_rows=p["rescan_max_rows"],
                                         max_cols=p["rescan_max_cols"])
        row_no, why = cache[key]
        if row_no:
            try:
                f.at_hint = f"第 {int(row_no)} 行"
            except (AttributeError, ValueError):    # 契约里没这一格就算了，不抛
                continue
            stat["hit"] += 1
        elif why:
            stat["why"][why] = stat["why"].get(why, 0) + 1
    return stat


def say(stat: dict) -> str:
    """把统计写成一句中文人话，给提示条用。没什么可说的就返回空串。

    **只说查过的那些**。一条发现本来就不指向某个表格（缺件说明、跨框合成出处），
    没有行号是正常的，不该在提示条里当成「失败」报数——那样会把「这一项没核成」
    与「行号没查到」搅在一起。
    """
    hit = int(stat.get("hit") or 0)
    eligible = int(stat.get("eligible") or 0)
    if not eligible:
        return ""
    bits = [f"定位到行号 {hit} 条"]
    # **拿 eligible 减，不拿 looked 减**：两者单位不同，见 `annotate` 的留档
    miss = eligible - hit - int(stat.get("capped") or 0)
    if miss > 0:
        why = stat.get("why") or {}
        top = max(why, key=why.get) if why else ""
        bits.append(f"另有 {miss} 条查不到行号" + (f"（{top}）" if top else ""))
    if stat.get("capped"):
        bits.append(f"还有 {stat['capped']} 条没查（一次最多查 {params().get('max_lookups')} 处）")
    return "；".join(bits) + "。"
