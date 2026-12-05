# -*- coding: utf-8 -*-
"""ERP 数据字典只读探查：胶深档、包装方式、运输方式、附加费名称这几本字典 ERP 是在哪一个窗里加的、加的时候交哪几格（2026-12-04）。

为什么要有这个脚本
------------------
用户 2026-12-04：「所有在erp里可以新建的都需要能新建」，勾了「胶深档」「包装方式、运输方式」「附加费名称」。这几样在 ERP 里是
数据字典里的一条（`/DataDict/List?dicttype=ddItemHJPly / sdPackType / sdTranType / sdOtherFee`，录进 ERP 那一路只读过它们），
**加一条走哪个接口、交哪几格，没登录看不到**：维护字典的那个窗的前端脚本只有登录之后才读得到，我们手上没有它（不登录读到的
`/app/view/datadict/*.js` 是 404）；`/BaseInfo/Add` 这一类写接口**不碰**（不登录也会执行，探的时候也不许往里交任何东西）。
所以先只读地看清楚：照它印出来的接口与几格写「加一条」，**第一次真加要员工在场、在测试字典里加一条再删掉**。

它做什么（全是 GET，不写 ERP、不写库）
----------------------------------
用这台电脑上存着的 ERP 账号（设置页「账号」那一组里填的，`bll/erp_api/account.py`）开一次会话：
- `/SysMenu/UserAllMenuTree`：这个账号能进的菜单里，名字带 字典 / 基础资料 / 包装 / 运输 / 费用 / 胶深 / 半成品 / 产品定义 的那几项
  （菜单名、控制器 MenuCtrl、窗的 xtype MenuUrl）；
- 照那几项的控制器读前端脚本（`/app/controller/<控制器>.js` 和它点名的 model / store / view），印出脚本里的接口地址、
  model 的字段名、proxy 的 create / update / read / destroy；
- `/DataDict/List` 与 `/DataDict/DefinePro` 对那四本字典各读一次：**只印条数、键名与类型**（不印字典里的值）；
- `/BaseInfo/Parent?p=p`（基础资料的类别清单，ERP 基础资料窗打开时就读这一个）：名字带上面那几个字的类别。
不印口令。字典与菜单的名字是 ERP 的设置、不是客户数据，照印。

跑法（装着程序、存了 ERP 账号的电脑上，源码目录里）
----------------------------------
    .venv\\Scripts\\python.exe -X utf8 tools\\erp_dict_probe.py
    .venv\\Scripts\\python.exe -X utf8 tools\\erp_dict_probe.py --out dict_probe.json
**不是 pytest 的一部分**（测试全程不连 ERP；`tests/test_erp_dict_probe.py` 拿假 ERP 跑它）。

2026-12-04 在开发机上用一位营运的账号跑过一次（口令只经环境变量传）：胶深在「生产字典」窗（ProduceDicts）、另三本在「销售字典」窗（SaleDicts），
加一条走 `/DataDict/Add`，照它写成了 `bll/erp_api/datadict.py`（读到的写在那份文件头与代码地图 31 号五之八）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ABOUT = "ERP 数据字典只读探查：维护字典的窗走哪个接口、交哪几格（只读，不印字典里的值）。"

MENU_TREE = "/SysMenu/UserAllMenuTree"
#: 菜单名带这几个字的才看
MENU_WORDS = re.compile(r"字典|基础资料|基础数据|包装|运输|费用|附加|胶深|半成品|产品定义")
#: 要看的四本字典（录进 ERP 那一路读的就是这几本）
DICTS = ("ddItemHJPly", "sdPackType", "sdTranType", "sdOtherFee")
#: 最多读几份脚本
MAX_SCRIPTS = 24
_URL_RE = re.compile(r"""['"](/[A-Za-z]\w*/[A-Za-z]\w*)(?:\?[^'"]*)?['"]""")
_LIST_RE = {k: re.compile(rf"\b{k}\s*:\s*\[([^\]]*)\]") for k in ("models", "stores", "views")}
_NAME_RE = re.compile(r"""['"]([\w.]+)['"]""")
_FIELD_RE = re.compile(r"""name\s*:\s*['"](\w+)['"]""")
_API_RE = re.compile(r"""\b(create|update|read|destroy)\s*:\s*['"]([^'"]+)['"]""")
#: 一个控制器的名字只许是这样（菜单里交回来的拼进路径之前先核）
_IDENT = re.compile(r"^[A-Za-z][\w]{0,63}$")


def _script(session, path: str) -> str:
    """读一份前端脚本（GET）。没有这份文件、读不出回空串；不为它重新登录。ERP 找不到脚本交回一句 JSON，也当没有。"""
    from bll.erp_api.session import ErpError

    try:
        text = session._request("GET", path, retry=False).text or ""      # noqa: SLF001 - 只读一份静态脚本
    except ErpError as exc:
        if exc.code in ("blocked", "config", "network"):
            raise
        return ""
    return "" if text.lstrip().startswith(("{", "<")) else text


def _shape(rows) -> dict:
    """几行字典：{"count": 条数, "keys": {键: 类型}}（不带值）。"""
    keys: dict = {}
    for row in rows or []:
        if isinstance(row, dict):
            for k, v in row.items():
                keys.setdefault(str(k), type(v).__name__)
    return {"count": len(rows or []), "keys": keys}


def menu_hits(session) -> dict:
    """这个账号的菜单里名字带 `MENU_WORDS` 那几个字的项：{"items": [{"name", "ctrl", "xtype", "code"}], "error": ""}。"""
    from bll.erp_api.session import ErpError

    try:
        tree = session.get_json(MENU_TREE)
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return {"items": [], "error": exc.said}
    out, seen = [], set()

    def walk(node) -> None:
        if isinstance(node, list):
            for x in node:
                walk(x)
            return
        if not isinstance(node, dict):
            return
        name = str(node.get("MenuName") or node.get("text") or "")
        if name and MENU_WORDS.search(name):
            item = {"name": name, "ctrl": str(node.get("MenuCtrl") or ""), "xtype": str(node.get("MenuUrl") or ""),
                    "code": str(node.get("MenuCode") or "")}
            key = (item["name"], item["ctrl"], item["xtype"])
            if key not in seen:
                seen.add(key)
                out.append(item)
        kids = node.get("children")
        if isinstance(kids, str):                # ERP 交回来的 children 是一段 JSON 字串
            try:
                kids = json.loads(kids)
            except ValueError:
                kids = None
        walk(kids)

    walk(tree if isinstance(tree, list) else [tree])
    return {"items": out, "error": ""}


def _script_paths(ctrl_text: str) -> list[str]:
    paths = []
    for kind, folder in (("models", "model"), ("stores", "store"), ("views", "view")):
        found = _LIST_RE[kind].search(ctrl_text)
        for name in _NAME_RE.findall(found.group(1)) if found else []:
            short = name.split("XZ.")[-1].replace(f"{folder}.", "", 1) if name.startswith("XZ.") else name
            parts = [p for p in short.split(".") if re.match(r"^\w+$", p)]
            if parts:
                paths.append(f"/app/{folder}/" + "/".join(parts) + ".js")
    return paths


def scripts_for(session, ctrls: list[str]) -> dict:
    """几个控制器和它们点名的 model / store / view 脚本里的接口地址、model 字段、proxy 那几格。
    交回 {"scanned": [读到的], "missing": [没读到的], "found": [{"file", "urls", "fields", "api"}]}。"""
    queue = [f"/app/controller/{c}.js" for c in ctrls if _IDENT.match(c)]
    scanned, missing, found, done = [], [], [], set()
    while queue and len(done) < MAX_SCRIPTS:
        path = queue.pop(0)
        if path in done:
            continue
        done.add(path)
        text = _script(session, path)
        if not text:
            missing.append(path)
            continue
        scanned.append(path)
        if path.startswith("/app/controller/"):
            queue += [p for p in _script_paths(text) if p not in done]
        urls = sorted(set(_URL_RE.findall(text)))
        fields = sorted(set(_FIELD_RE.findall(text))) if path.startswith("/app/model/") else []
        api = {k: v for k, v in _API_RE.findall(text)}
        found.append({"file": path, "urls": urls, "fields": fields, "api": api})
    return {"scanned": scanned, "missing": missing, "found": found}


def dict_shapes(session) -> list[dict]:
    """那四本字典各读两种（List / DefinePro）：条数、键名与类型，没读成写原因。"""
    from bll.erp_api import catalog
    from bll.erp_api.session import ErpError

    out = []
    for name in DICTS:
        for path, params in (("/DataDict/List", {"dicttype": name}), ("/DataDict/DefinePro", {"dicttype": name, "p": "p"})):
            try:
                rows = catalog.records(session.get_json(path, params))
                out.append(dict(_shape(rows), dict=name, path=path, error=""))
            except ErpError as exc:
                if exc.code == "stopped":
                    raise
                out.append({"dict": name, "path": path, "count": 0, "keys": {}, "error": exc.said})
    return out


def baseinfo_sorts(session) -> dict:
    """基础资料的类别清单里名字带 `MENU_WORDS` 那几个字的：{"items": [{"SortType", "SortName"}], "count": 共几类, "error": ""}。"""
    from bll.erp_api import catalog
    from bll.erp_api.session import ErpError

    try:
        rows = catalog.records(session.get_json("/BaseInfo/Parent", {"p": "p"}))
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return {"items": [], "count": 0, "error": exc.said}
    items = [{"SortType": str(r.get("SortType") or ""), "SortName": str(r.get("SortName") or "")}
             for r in rows if isinstance(r, dict) and MENU_WORDS.search(str(r.get("SortName") or ""))]
    return {"items": items, "count": len(rows), "error": ""}


def run(session) -> dict:
    """整趟探查（只读）。"""
    menus = menu_hits(session)
    ctrls = []
    for item in menus["items"]:
        if item["ctrl"] and item["ctrl"] not in ctrls:
            ctrls.append(item["ctrl"])
    return {"menus": menus, "scripts": scripts_for(session, ctrls), "dicts": dict_shapes(session),
            "baseinfo": baseinfo_sorts(session)}


def report_lines(result: dict) -> list:
    """探查结果排成给人看的几行。"""
    lines = []
    menus = result.get("menus") or {}
    lines.append("【菜单里相关的几项】")
    if menus.get("error"):
        lines.append(f"  没读成：{menus['error']}")
    for item in menus.get("items") or []:
        lines.append(f"  {item['name']}　控制器 {item['ctrl'] or '无'}　窗 {item['xtype'] or '无'}　编号 {item['code']}")
    if not menus.get("error") and not menus.get("items"):
        lines.append("  没有")
    scripts = result.get("scripts") or {}
    lines += ["", "【前端脚本】"]
    for hit in scripts.get("found") or []:
        lines.append(f"  {hit['file']}")
        for k, v in sorted((hit.get("api") or {}).items()):
            lines.append(f"    proxy {k}: {v}")
        if hit.get("fields"):
            lines.append("    字段：" + "、".join(hit["fields"]))
        for url in hit.get("urls") or []:
            lines.append(f"    {url}")
    for path in scripts.get("missing") or []:
        lines.append(f"  没读到：{path}")
    lines += ["", "【四本字典】"]
    for d in result.get("dicts") or []:
        head = f"  {d['dict']}　{d['path']}"
        if d.get("error"):
            lines.append(f"{head}　没读成：{d['error']}")
            continue
        keys = "、".join(f"{k}:{t}" for k, t in sorted(d["keys"].items())) or "无"
        lines.append(f"{head}　{d['count']} 条　键：{keys}")
    base = result.get("baseinfo") or {}
    lines += ["", "【基础资料的类别】"]
    if base.get("error"):
        lines.append(f"  没读成：{base['error']}")
    else:
        lines.append(f"  共 {base.get('count', 0)} 类，名字相关的：" + ("、".join(
            f"{i['SortName']}（{i['SortType']}）" for i in base.get("items") or []) or "没有"))
    return lines


def main(argv=None, *, open_session=None) -> int:
    parser = argparse.ArgumentParser(description=ABOUT)
    parser.add_argument("--out", default="", help="把结果存成 JSON 的文件名")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    from bll.erp_api import session as erp_session

    opener = open_session or erp_session.open_session
    try:
        with opener() as session:
            result = run(session)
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
