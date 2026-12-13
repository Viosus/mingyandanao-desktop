"""把一家厂的一个项目文件夹（一份框架合同）与它的接单工作模式写进它的公司库（2026-12-13；缺省只列计划，一个字不写）。

    python tools/seed_project.py --db <那一家的 db.yaml>             # 只列计划
    python tools/seed_project.py --db <那一家的 db.yaml> --apply     # 真写，写完从库里读回来对一遍

--db 收一份 db.yaml（公司云库，engine 要是 mysql）或一个已有的 SQLite 库文件（试跑用），连法借 `tools/seed_order_package.py`
（口令一个字不印）。两份种子缺省跟着中融那一家的资料走（不随包发）：
- 项目：`docs/案例1-五局-正奇未来城/中融知识库种子/项目-正奇未来城.yaml`（`key` / `title` / `project`，写法照 `bll/projects/model.parse_project`）；
- 工作模式：`docs/中融玻璃_接单工作模式指令.md` 那条横线之后的正文，名字与工具组用 --mode-name / --mode-groups 改。
别的厂另写自己的两份，用 --project-file / --mode-file 指过去；不要工作模式给 --no-mode。

口径（同 `seed_order_package.py`）：
- 先照程序的读法把种子校一遍（`parse_project`；工作模式的名字、指令长短照 `work_modes.settings()`、工具组要在 `TOOL_GROUPS` 里），
  说不通当场停、一个字不写，返回 2；
- 项目：库里没有这个编号才写；一样的不写；**不一样的不动、只列出来**——库里那一份可能已经在明言AI 里改过（`project_set`）；
- 工作模式：公司共享里没有同名的才写；一样的不写；不一样的不动、只列出来（要换照正本重贴，在明言AI「模式切换」里改，或先删再写）。
  写法照 `work_modes.save` 存下的样子（一行 `chat-mode:<随机串>`、owner 空 = 公司共享），不走 `save`——它要登录的人有
  「维护 AI 规则」，种子脚本没有登录的人；写完用 `work_modes.load_custom` 读回来对；
- **写进真库之前先把这里列出来的清单给用户看**。`--apply` 写完读回来对，对不上返回 1。
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SEED_DIR = ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子"
DEFAULT_PROJECT_FILE = SEED_DIR / "项目-正奇未来城.yaml"
DEFAULT_MODE_FILE = ROOT / "docs" / "中融玻璃_接单工作模式指令.md"
DEFAULT_MODE_NAME = "中融接单"
DEFAULT_MODE_GROUPS = "project,orders,pricing,files"
#: 写进 updated_by 的来历
BY = "种子脚本（tools/seed_project.py）"


def mode_text(path) -> str:
    """指令正本 → 发给模型的那一段：第一条 `---` 横线之后的正文（前面是给人看的说明）。"""
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"文件不在：{p}")
    text = p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    head, sep, body = text.partition("\n---\n")
    return (body if sep else text).strip()


def plan_project(conn, seed: dict) -> tuple[bool, list[str]]:
    """(要不要写, 计划那几行)。"""
    from bll.projects import store
    from bll.projects.model import parse_project, project_dict

    key, title, raw = seed["key"], seed["title"], seed["project"]
    want = parse_project(key, raw, title=title)
    lines = [f"项目「{want.name}」（编号 {key}）：需方 {want.customer or '未提供'}，合同号 {want.contract_no or '未提供'}，"
             f"合同额 {want.contract_amount}，补充协议 {len(want.supplements)} 份，暂估量 {len(want.quantities)} 个规格，"
             f"附加计费 {'、'.join(x.name for x in want.extras) or '无'}，联动调价台账 {want.ledger or '未提供'}，"
             f"认批次的提料单编号前缀 {'、'.join(want.takeoff_prefixes) or '无'}，备料算不算钱 "
             f"{'未定' if want.settings.bill_spare is None else ('算' if want.settings.bill_spare else '不算')}。"]
    row = store.project_row(conn, key)
    if row is None:
        lines.append("库里没有这个项目：写。")
        return True, lines
    try:
        have = parse_project(key, json.loads(row["values_json"] or "{}"), title=row["title"] or "")
    except ValueError as exc:
        lines.append(f"库里那一份读不出（{exc}）：不动。")
        return False, lines
    if project_dict(have) == project_dict(want) and have.name == want.name:
        lines.append("库里那一份和种子一样：不写。")
        return False, lines
    lines.append("库里已经有这个项目、和种子不一样（可能已经在明言AI 里改过）：不动。")
    return False, lines


def plan_mode(conn, name: str, text: str, groups: tuple) -> tuple[bool, list[str]]:
    from bll.ai import work_modes

    custom, why = work_modes.load_custom(conn, "")
    if why:
        return False, [f"工作模式读不出来：{why}，不动。"]
    lines = [f"工作模式「{name}」（公司共享）：工具组 {'、'.join(groups)}，指令 {len(text)} 字。"]
    same = [m for m in custom if not m.owner and m.name == name]
    if not same:
        lines.append("公司共享里没有这个名字：写。")
        return True, lines
    m = same[0]
    if m.instructions == text and set(m.groups) == set(groups):
        lines.append("公司共享里那一个和正本一样：不写。")
        return False, lines
    lines.append("公司共享里已经有这个名字、和正本不一样：不动。")
    return False, lines


def write_mode(conn, name: str, text: str, groups: tuple) -> None:
    from bll import clock
    from bll.ai import work_modes

    values = json.dumps({"owner": "", "instructions": text, "groups": list(groups), "strong": False,
                         "updated_by": BY}, ensure_ascii=False)
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                 (work_modes.FORM_PREFIX + uuid.uuid4().hex[:16], None, name, values, clock.now_str()))
    conn.commit()


def main(argv: list) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老环境、测试里接管的输出没有 reconfigure
        pass
    ap = argparse.ArgumentParser(description="把一家厂的项目文件夹与接单工作模式写进它的公司库（缺省只列计划）")
    ap.add_argument("--db", required=True, help="目标公司库的 db.yaml（或一个已有的 SQLite 库文件）")
    ap.add_argument("--project-file", default=str(DEFAULT_PROJECT_FILE), help="项目种子 YAML（key / title / project）")
    ap.add_argument("--mode-file", default=str(DEFAULT_MODE_FILE), help="工作模式指令正本（横线之后是正文）")
    ap.add_argument("--mode-name", default=DEFAULT_MODE_NAME, help="工作模式的名字")
    ap.add_argument("--mode-groups", default=DEFAULT_MODE_GROUPS, help="一开始就开着的工具组，逗号隔开")
    ap.add_argument("--no-mode", action="store_true", help="只写项目，不写工作模式")
    ap.add_argument("--apply", action="store_true", help="真写（不带只列计划）")
    args = ap.parse_args(argv)

    from bll.ai import work_modes
    from bll.ai.tools import TOOL_GROUPS
    from bll.projects import store
    from bll.projects.model import parse_project, project_dict
    from tools.seed_order_package import _connect, _load_yaml

    seed = _load_yaml(args.project_file)
    try:
        if set(seed) - {"key", "title", "project"} or not isinstance(seed.get("project"), dict):
            raise ValueError("项目种子要写成 key / title / project 三项")
        want = parse_project(str(seed.get("key") or ""), seed["project"], title=str(seed.get("title") or ""))
        name, text, groups = "", "", ()
        if not args.no_mode:
            name = str(args.mode_name or "").strip()
            text = mode_text(args.mode_file)
            groups = tuple(g.strip() for g in str(args.mode_groups or "").split(",") if g.strip())
            conf = work_modes.settings()
            bad = [g for g in groups if g not in TOOL_GROUPS]
            if bad:
                raise ValueError("没有这几组工具：" + "、".join(bad))
            if not name or len(name) > conf["name_max"]:
                raise ValueError(f"工作模式名字要有、最多 {conf['name_max']} 个字")
            if not text or len(text) > conf["instructions_max"]:
                raise ValueError(f"工作模式指令要有、最多 {conf['instructions_max']} 个字（现在 {len(text)} 字）")
    except ValueError as exc:
        print(f"种子说不通，一个字没写：{exc}")
        return 2
    conn, where = _connect(args.db)
    try:
        print(f"目标库：{where}")
        print()
        print(f"【项目文件夹】（种子：{args.project_file}）")
        write_project, lines = plan_project(conn, seed)
        print("\n".join(lines))
        write_m = False
        if not args.no_mode:
            print()
            print(f"【工作模式】（正本：{args.mode_file}）")
            write_m, lines = plan_mode(conn, name, text, groups)
            print("\n".join(lines))
        print()
        if not args.apply:
            print("（只列了计划，没有写；真写加 --apply）")
            return 0
        if write_project:
            store.save_project(conn, want.key, seed["project"], title=str(seed.get("title") or ""), note=BY)
        if write_m:
            write_mode(conn, name, text, groups)
        bad = []
        if write_project:
            back, why = store.load_project(conn, want.key)
            if back is None or project_dict(back) != project_dict(want):
                bad.append(f"项目读回来和种子对不上（{why or '内容不一样'}）")
        if write_m:
            custom, why = work_modes.load_custom(conn, "")
            got = [m for m in custom if not m.owner and m.name == name]
            if not got or got[0].instructions != text or set(got[0].groups) != set(groups):
                bad.append(f"工作模式读回来和正本对不上（{why or '内容不一样'}）")
        if bad:
            print("写了，但" + "；".join(bad) + "。")
            return 1
        done = [x for x, on in (("项目文件夹", write_project), ("工作模式", write_m)) if on]
        print(("已写进目标库：" + "、".join(done) + "，读回来对过了。") if done else "没有要写的。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
