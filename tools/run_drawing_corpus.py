"""图纸组逐张跑一遍：读图 → 和这张图的标准比 → 打一张命中表（2026-11-28）。

    python tools/run_drawing_corpus.py               # 有标准的全跑，打命中表
    python tools/run_drawing_corpus.py --only 百泰    # 文件夹名里带这几个字的
    python tools/run_drawing_corpus.py --show 百泰    # 印出程序从这张图读到的（写标准、查问题时对照用）
    python tools/run_drawing_corpus.py --json 结果.json
    python tools/run_drawing_corpus.py --llm docs/accesskey和apikey/llm.test.zr.yaml   # 图上画的表交真模型认（沙箱、测试 key）

图纸组在 `docs/图纸组/`（不进 git，同比对组）：每张图一个文件夹，`图纸.dxf`（读它，不依赖 CAD 转换器）、原 DWG（有的话）、
`对照/`（员工照这张图开的合同 / 料单）、`标准.json`。判法与标准怎么写见 `tools/drawing_facts.py` 文件头。
全程在沙箱里跑：数据盘、公司库、云存储一个字节不碰。不给 `--llm` 是零模型（`main._isolate_db_for_selftest`）——2026-12-18 第四笔 B7 起
图上画的表（编号 / 宽 / 高 / 数量那种横排表）交认表认行、要问模型，零模型时读不出（17-外协海智和附框那张就靠它），照实判；
给了 `--llm` 走 `measure_doc_fill._sandbox`（同比对组真跑：只读进内存、按锦绣前程的本厂资料与规则）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "tools"))


def _isolate(llm: str = "") -> None:
    if llm:
        import measure_doc_fill as mdf

        mdf._sandbox(source_first=False, llm_path=Path(llm))  # noqa: SLF001 - 同比对组真跑那一份沙箱
        return
    import main

    main._isolate_db_for_selftest()


def _show(folder: Path) -> None:
    import drawing_facts as df

    f = df.read_facts(folder / df.DRAWING_NAME)
    print(f"== {folder.name}  读得了={f['读得了']} {f['为什么读不了']}")
    print(f"小图 {f['小图']} 张")
    for s in f["小图明细"]:
        print(f"   {s['图号']!r} {s['图名']!r} 配置={s['配置']}")
    print(f"玻璃 {len(f['玻璃'])} 个编号")
    for k, rows in f["玻璃"].items():
        print(f"   {f['玻璃原文'][k]}: " + "、".join(f"{r['宽']}×{r['高']}×{r['数量']}" for r in rows))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="图纸组回归：逐张读图、和标准比")
    ap.add_argument("--only", default="", help="只跑文件夹名里带这几个字的")
    ap.add_argument("--show", default="", help="印出程序从这张图读到的东西")
    ap.add_argument("--json", default="", help="把逐项结果写进这个文件")
    ap.add_argument("--llm", default="", help="模型配置 yaml（测试 key，只读进内存）：给了才让图上画的表交模型认")
    args = ap.parse_args(argv)

    import drawing_facts as df

    _isolate(args.llm)
    root = df.corpus_root()
    if args.show:
        for d in sorted(root.iterdir()):
            if d.is_dir() and args.show in d.name and (d / df.DRAWING_NAME).is_file():
                _show(d)
        return 0
    items = [d for d in df.corpus_items(root) if args.only in d.name]
    if not items:
        print(f"{root} 里没有带标准的图。")
        return 1
    out: list[dict] = []
    tally = {df.OK: 0, df.KNOWN: 0, df.WRONG: 0}
    want_total = got_total = 0
    for d in items:
        std = df.load_standard(d) or {}
        t0 = time.time()
        facts = df.read_facts(d / df.DRAWING_NAME)
        res = df.check(facts, std)
        v = df.verdict(res)
        tally[v] += 1
        glass_std = std.get("玻璃")
        if isinstance(glass_std, dict):
            want = {df.fold(k) for k in glass_std}
            want_total += len(want)
            got_total += len(want & set(facts["玻璃"]))
        print(f"{v}  {d.name}  （{time.time() - t0:.1f} 秒）")
        for i in res:
            mark = "  " if i.verdict == df.OK else ("~ " if i.verdict == df.KNOWN else "X ")
            print(f"     {mark}{i.key}：{i.detail}")
        stale = df.stale_known(res, std)
        if stale:
            print(f"     （已经对了、可以从「已知不稳」里拿掉：{'、'.join(stale)}）")
        out.append({"图": d.name, "判": v, "项": [i.__dict__ for i in res], "可以收紧": stale})
    print(f"\n共 {len(items)} 张：对 {tally[df.OK]}、已知 {tally[df.KNOWN]}、错 {tally[df.WRONG]}；"
          f"玻璃编号认出 {got_total} / {want_total}")
    if args.json:
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 2 if tally[df.WRONG] else 0


if __name__ == "__main__":
    raise SystemExit(main())
