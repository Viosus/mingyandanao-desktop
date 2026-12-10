# -*- coding: utf-8 -*-
"""ERP 生产任务单只读探查：任务单与明细那几个接口到底交回哪些键（2026-12-02，车间草稿本）。

为什么要有这个脚本
------------------
车间草稿本要从 ERP 读生产任务单（`bll/erp_api/tasks.py`）。这个脚本只读地印出几个接口交回的**键名与类型**，照它改
`tasks.FIELD_MAP`（只改那一处）。**2026-12-02 用一位营运的 ERP 账号在锦绣前程的真 ERP 上跑过**，答案写进了 `tasks.py` 文件头
（任务单内码 `Id`、完工按 `WGNum` / `WWGNum`、加工要求与图号在 `WorkCnt`、流程卡 `/StepCard/List` 与 `/StepCard/Line`、
`IsFinished` 不是走完流程、两处登录不互踢）。ERP 换了版本、或接别家 ERP 时再跑一次对一遍。

它做什么（全是 GET，不写 ERP、不写库）
----------------------------------
用这台电脑上存着的 ERP 账号（设置页「账号」那一组里填的，`bll/erp_api/account.py`）开一次会话，对给的那张 JX 订单：
- `tasks.probe`：订单表头、任务单清单（带订单号 / 不带订单号各一次）、任务单明细（按订单号 / 按任务单号）、订单明细、
  流程卡清单、第一张卡在哪一行，各印**键名与值的类型**，外加这一格的值长得像什么（订单号 / 任务单号 / 像流程卡号 /
  像日期 / 带图号 / 像工艺流程）；
- ERP 前端脚本里带 ProduceTask / TaskLine / 流程卡字样的接口地址（读得到几份脚本算几份，找不到就说找不到）；
- 加 `--recent-days N`：再数一下订单清单里近 N 天的订单有几张（只印张数，验 `tasks.recent_orders` 那条翻页写法）。
**不印任何值**：客户名、尺寸、单价金额一个都不印（单价金额类的键连类型都打码）；不印口令。印出来的只有订单号（你自己敲的）、
键名、类型、条数。

跑法（装着程序的电脑上，源码目录里）
----------------------------------
    .venv\\Scripts\\python.exe -X utf8 tools\\erp_task_probe.py <JX 订单号>
    .venv\\Scripts\\python.exe -X utf8 tools\\erp_task_probe.py <JX 订单号> --out probe.json --recent-days 7
挑一张已经审到生效、任务单不止一张的订单（一张订单一张任务单时，看不出明细行是怎么分到各张任务单的）。
**不是 pytest 的一部分**（测试全程不连 ERP）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ABOUT = "ERP 生产任务单只读探查：印出任务单与明细那几个接口交回的键名与类型（不印值）。"

#: 先读这一份，再照里面出现的类名与下面几个猜的名字去读各自的脚本
APP_SCRIPT = "/App/app.js"
SCRIPT_DIRS = ("model", "store", "controller", "view")
GUESSED_CLASSES = ("ProduceTask", "ProduceTaskLine", "ProduceTaskDtl", "FlowCard")
#: 最多读几份脚本
MAX_SCRIPTS = 16
_KEYWORD_RE = re.compile(r"ProduceTask|TaskLine|FlowCard|LCK|流程卡", re.IGNORECASE)
_CLASS_RE = re.compile(r"""['"]([A-Za-z][\w.]*(?:ProduceTask|TaskLine|FlowCard)\w*)['"]""")
_URL_RE = re.compile(r"""['"](/[A-Za-z]\w*/[A-Za-z]\w*)(?:\?[^'"]*)?['"]""")


def _script(session, path: str) -> str:
    """读一份前端脚本（GET）。没有这份文件、读不出回空串；不为它重新登录。"""
    from bll.erp_api.session import ErpError

    try:
        return session._request("GET", path, retry=False).text or ""      # noqa: SLF001 - 只读一份静态脚本
    except ErpError as exc:
        if exc.code in ("blocked", "config", "network"):
            raise
        return ""


def front_end_urls(session) -> dict:
    """ERP 前端脚本里带 ProduceTask / TaskLine / 流程卡字样的接口地址。
    交回 {"scanned": [读到的脚本], "urls": [{"file", "url"}], "said": 一句}。"""
    paths = [APP_SCRIPT]
    app = _script(session, APP_SCRIPT)
    names = list(GUESSED_CLASSES)
    for found in _CLASS_RE.findall(app):
        short = found.rpartition(".")[2]
        if short not in names:
            names.append(short)
    for name in names:
        for folder in SCRIPT_DIRS:
            paths.append(f"/app/{folder}/{name}.js")
    scanned, urls, seen = [], [], set()
    for path in paths[:MAX_SCRIPTS]:
        text = app if path == APP_SCRIPT else _script(session, path)
        if not text:
            continue
        scanned.append(path)
        for line in text.splitlines():
            for url in _URL_RE.findall(line):
                if (_KEYWORD_RE.search(url) or _KEYWORD_RE.search(line)) and (path, url) not in seen:
                    seen.add((path, url))
                    urls.append({"file": path, "url": url})
    if not scanned:
        said = "读不出 ERP 的前端脚本。"
    elif not urls:
        said = f"读了 {len(scanned)} 份前端脚本，没找到带 ProduceTask / TaskLine / 流程卡字样的接口地址。"
    else:
        said = f"读了 {len(scanned)} 份前端脚本，找到 {len(urls)} 个带 ProduceTask / TaskLine / 流程卡字样的接口地址。"
    return {"scanned": scanned, "urls": urls, "said": said}


def run(session, order_no: str, *, recent_days: int = 0) -> dict:
    """整趟探查（只读）。交回 {"probe": tasks.probe 的结果, "front": front_end_urls 的结果, "recent": {…}}。"""
    from bll.erp_api import tasks
    from bll.erp_api.session import ErpError

    out = {"probe": tasks.probe(session, order_no), "front": front_end_urls(session), "recent": {}}
    if recent_days > 0:
        try:
            got = tasks.recent_orders(session, recent_days)
            out["recent"] = {"days": recent_days, "count": len(got), "error": ""}
        except ErpError as exc:
            out["recent"] = {"days": recent_days, "count": 0, "error": exc.said}
    return out


def report_lines(result: dict) -> list:
    """探查结果排成给人看的几行（只有键名、类型、条数）。"""
    from bll.erp_api import tasks

    probe = result.get("probe") or {}
    lines = [f"订单号 {probe.get('order_no', '')}", ""]
    for call in probe.get("calls") or []:
        lines.append(f"【{call['name']}】{call['path']}（参数：{'、'.join(call['params']) or '无'}）")
        if not call["ok"]:
            lines += [f"  没读成：{call['error']}", ""]
            continue
        lines.append(f"  {call['count']} 行" + (f"；顶层 {call['top']}" if call["top"] else ""))
        for key in sorted(call["keys"]):
            hint = call["hints"].get(key, "")
            lines.append(f"  {key}: {call['keys'][key]}" + (f"　样子：{hint}" if hint else ""))
        lines.append("")
    titles = {"order": "订单抬头", "task": "任务单", "line": "任务单明细", "card": "流程卡"}
    for part, mapping in (probe.get("mapping") or {}).items():
        lines.append(f"【归一字段对上了哪个键 · {titles.get(part, part)}】")
        for name, key in mapping.items():
            tried = "、".join(tasks.FIELD_MAP[part][name])
            known = "" if not key or key in tasks.SEEN[part] else "（这个键原先是猜的）"
            lines.append(f"  {name}: {key}{known}" if key else f"  {name}: 没找到（试过 {tried}）")
        lines.append("")
    front = result.get("front") or {}
    lines.append("【前端脚本里的接口地址】")
    lines.append("  " + str(front.get("said", "")))
    for hit in front.get("urls") or []:
        lines.append(f"  {hit['url']}　（{hit['file']}）")
    recent = result.get("recent") or {}
    if recent:
        lines.append("")
        lines.append(f"【近 {recent['days']} 天的订单】" + (f"没读成：{recent['error']}" if recent["error"]
                                                       else f"{recent['count']} 张"))
    return lines


def main(argv=None, *, open_session=None) -> int:
    parser = argparse.ArgumentParser(description=ABOUT)
    parser.add_argument("order_no", help="一张 ERP 里已经审到生效的 JX 订单号")
    parser.add_argument("--out", default="", help="把结果存成 JSON 的文件名")
    parser.add_argument("--recent-days", type=int, default=0, help="再数一下近几天的订单有几张（0 = 不数）")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    from bll.erp_api import session as erp_session

    opener = open_session or erp_session.open_session
    try:
        with opener() as session:
            result = run(session, args.order_no, recent_days=args.recent_days)
    except erp_session.ErpError as exc:
        print(f"没探成：{exc.said}")
        return 1
    print("\n".join(report_lines(result)))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        print(f"\n已存到 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
