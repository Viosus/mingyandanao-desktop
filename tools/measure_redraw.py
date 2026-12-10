# -*- coding: utf-8 -*-
"""手画图转绘「读草图」那一步的量法：沙箱真跑，打真的视觉模型（2026-12-02）。

量什么
------
① **现画的图**（缺省）：把几种图型的参数照标准画成 CAD、渲成一张 PNG，当成草图交给 `sketch_read.read_sketch`，
   读回来的参数与原来那一份逐格比（确认窗的每一行，`redraw_review.rows`；孔、开口这些不看先后），再看
   「照读回来的参数重画一遍，圆与每条标注的数对不对得上原来那一张」。
   这量的是**链路通不通、干净的图读不读得对**；手写的字认得准不准它量不了。
② **真草图**（`--sketches 目录`，缺省 `docs/手画图组/`，里面的图片与扫描件 PDF）：旁边有同名 `.json`
   （参数真值，`SketchSpec` 的样子）就逐格比，没有就只报读出了什么。

每一格分四种：读对、读错（同一格读成了别的数）、漏读（原来有、没读出）、多读（原来没有、读出来了）。
图上读来的数在确认窗里一律待核——读错的那几格靠人对着原图改；这里量的是人要改几格。

口径
----
- 一律经 `measure_doc_fill._sandbox`：测试那把 key、沙箱数据盘，真数据盘一个字节不写；
- 标准：`--standard` 给的那一份（一家公司导出的标准文件），不给用测试的中性夹具；不读公司库；
- 结果只落 `build/measure_redraw/<时间>/`（图、读回来的参数、每一格的对照），不进 git。

用法
----
    .venv\\Scripts\\python.exe -X utf8 tools/measure_redraw.py                       # 现画的每一种各读一遍
    .venv\\Scripts\\python.exe -X utf8 tools/measure_redraw.py --case 孔 --repeat 3
    .venv\\Scripts\\python.exe -X utf8 tools/measure_redraw.py --sketches docs/手画图组 --standard <标准.json>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff", ".pdf")
#: 圆弧玻璃那一张（`examples` 里没有：编辑器的示例图不摆它）
ARC_CASE = "圆弧玻璃"


def _arc_spec():
    from schemas.sketch import SketchSpec

    n = lambda v: {"v": float(v), "src": "typed"}  # noqa: E731
    return SketchSpec.model_validate({
        "kind": "arc_straight", "outline": {"kind": "rect", "height": n(1500)},
        "bend": {"radius": n(600), "angle": n(90), "straight_a": n(100), "straight_b": n(100), "thickness": n(12)}})


def load_standard(path: str) -> dict:
    """要用的那一份标准：给了文件读文件（坏的照实说、停下），不给用测试的中性夹具。"""
    from bll.dwg.draw import standard

    src = Path(path) if path else ROOT / "tests" / "fixtures" / "drawing_standard_neutral.json"
    std, problems = standard.loads(src.read_text(encoding="utf-8"))
    if std is None or problems:
        raise SystemExit(f"这份标准读不成（{src}）：" + "；".join(problems or ["不是一份标准"]))
    return std


def drawn_cases(std: dict, pick: str) -> list[tuple[str, object]]:
    """现画的那几张：(名字, 参数)。"""
    from bll.dwg.draw import examples

    out = [(name, examples.spec(name, std)) for name in examples.names(std)]
    out.append((ARC_CASE, _arc_spec()))
    return [(n, s) for n, s in out if s is not None and (not pick or pick in n)]


def render_case(spec, std: dict, png: Path) -> str:
    """照标准画成 CAD、渲成一张 PNG。空串 = 成了。"""
    import cad_look

    from bll.dwg import draw

    built = draw.build(spec, std)
    if not built.ok:
        return "；".join(built.problems)
    return cad_look.render_png(draw.to_doc(built), png, px=2400)


def cells(spec, std: dict) -> Counter:
    """一份参数里填了数的每一格（不看孔、开口的先后）：(哪一类的哪一格, 值) 的多重集。"""
    from bll.dwg import redraw_review as rv

    out: Counter = Counter()
    for r in rv.rows(spec, std):
        if r.kind in ("num", "ref") and r.value != "":
            out[(re.sub(r"\[\d+\]", "[]", r.path), r.label, r.value)] += 1
    return out


def compare_cells(truth: Counter, got: Counter) -> dict:
    """读对 / 读错 / 漏读 / 多读各几格。同一格（哪一类的哪一格）两边值不一样的配成「读错」，配不上的才算漏与多。"""
    right = sum((truth & got).values())
    missing, extra = truth - got, got - truth
    by_slot_m: Counter = Counter()
    by_slot_e: Counter = Counter()
    for (path, label, _v), n in missing.items():
        by_slot_m[(path, label)] += n
    for (path, label, _v), n in extra.items():
        by_slot_e[(path, label)] += n
    wrong = sum(min(n, by_slot_e.get(slot, 0)) for slot, n in by_slot_m.items())
    return {"真值": sum(truth.values()), "读对": right, "读错": wrong,
            "漏读": sum(missing.values()) - wrong, "多读": sum(extra.values()) - wrong,
            "不一样的格": [f"{label}（{path}）：原来 {v}" for (path, label, v) in missing]
            + [f"{label}（{path}）：读成 {v}" for (path, label, v) in extra]}


def same_drawing(truth, got, std: dict) -> str:
    """照读回来的参数（全部当核对过）重画，和原来那一张比圆与标注的数。回「一样」或哪儿不一样。"""
    from bll.dwg import draw
    from bll.dwg import redraw_review as rv
    from bll.dwg.draw import verify

    spec = got.model_copy(deep=True)
    for group in [r.path for r in rv.rows(spec, std) if r.kind == "group"]:
        rv.confirm(spec, group)
    a, b = draw.build(truth, std), draw.build(spec, std)
    if not b.ok:
        return "读回来的参数画不了：" + "；".join(b.problems[:2])
    draw.to_doc(a)
    draw.to_doc(b)
    ea, eb = verify.expected(a), verify.expected(b)
    said = []
    if ea["circles"] != eb["circles"]:
        said.append(f"圆不一样（原来 {sum(ea['circles'].values())} 个，读回 {sum(eb['circles'].values())} 个，"
                    f"对得上 {sum((ea['circles'] & eb['circles']).values())} 个）")
    if ea["dims"] != eb["dims"]:
        lost, more = ea["dims"] - eb["dims"], eb["dims"] - ea["dims"]
        said.append(f"标注的数不一样（少了 {sorted(lost.elements())[:6]}，多了 {sorted(more.elements())[:6]}）")
    if ea["segs"] != eb["segs"]:
        said.append(f"线段数不一样（{ea['segs']} 对 {eb['segs']}）")
    return "；".join(said) or "一样"


def read_once(image: Path, std: dict) -> tuple[object, float]:
    from bll.dwg import sketch_read

    data = image.read_bytes()
    if image.suffix.lower() == ".pdf":
        from bll.formats import content

        data = content.first_page_png(str(image))
    t0 = time.monotonic()
    out = sketch_read.read_sketch([data], std)
    return out, time.monotonic() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description="量一量手画图转绘读草图读得对不对（沙箱真跑，打真的视觉模型）")
    ap.add_argument("--case", default="", help="只跑名字里含这几个字的")
    ap.add_argument("--repeat", type=int, default=1, help="同一张读几遍（看稳不稳）")
    ap.add_argument("--standard", default="", help="用哪一份绘图标准（一家公司导出的标准文件）；不给用测试的中性夹具")
    ap.add_argument("--sketches", default="", help="真草图的目录（缺省 docs/手画图组，有就一起量）；给了这个就不量现画的")
    ap.add_argument("--once", action="store_true", help="只读一遍（不叫第二个模型）")
    ap.add_argument("--vision-model", default="", help="看图那一段换哪个模型（base_url 与 key 不动）")
    args = ap.parse_args()

    import measure_doc_fill as mdf

    std = load_standard(args.standard)
    print(f"沙箱：{mdf._sandbox(source_first=False, twice_on=not args.once, vision_model=args.vision_model)}", flush=True)

    from bll.ai.llm_client import load_llm_config
    from bll.dwg import redraw_review as rv
    from bll.dwg import sketch_read
    from schemas.sketch import SketchSpec

    if args.once:
        # 只读一遍：`redraw.twice` 关掉（沙箱里读的是随包模板，那一格开着）
        params_of = sketch_read.load_params
        sketch_read.load_params = lambda overrides=None: {**params_of(overrides), "twice": False}
    cfg = load_llm_config() or {}
    why = sketch_read._unready(cfg)
    if why:
        print(f"视觉模型用不上：{why}")
        return 2

    out_dir = ROOT / "build" / "measure_redraw" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs: list[tuple[str, Path, object]] = []           # (名字, 图, 真值或 None)
    if not args.sketches:
        for name, spec in drawn_cases(std, args.case):
            png = out_dir / f"{name}.png"
            said = render_case(spec, std, png)
            if said:
                print(f"{name}：这份标准画不了这一张（{said}），跳过")
                continue
            jobs.append((name, png, spec))
    folder = Path(args.sketches) if args.sketches else ROOT / "docs" / "手画图组"
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() not in IMAGE_SUFFIXES or (args.case and args.case not in f.stem):
                continue
            truth = None
            side = f.with_suffix(".json")
            if side.is_file():
                truth = SketchSpec.model_validate(json.loads(side.read_text(encoding="utf-8")))
            jobs.append((f"草图 {f.stem}", f, truth))
    if not jobs:
        print("没有可量的图。")
        return 2

    rows = []
    for name, image, truth in jobs:
        for k in range(max(1, args.repeat)):
            mark = mdf.TAPE.mark() if mdf.TAPE is not None else 0
            got, seconds = read_once(image, std)
            row = {"名字": name, "第几遍": k + 1, "秒": round(seconds, 1), "读成了": bool(got.ok), "那一句": got.said,
                   "待核": rv.pending(got.spec), "要注意的": list(got.flags),
                   "没用上的数": [s.text for s in got.spec.seen if not s.used and s.kind == "number"]}
            if truth is not None and got.ok:
                row.update(compare_cells(cells(truth, std), cells(got.spec, std)))
                row["重画"] = same_drawing(truth, got.spec, std)
            elif got.ok:
                row["读出的格"] = sum(cells(got.spec, std).values())
            if mdf.TAPE is not None:
                row["用量"] = mdf.tally(mdf.TAPE.since(mark))
            (out_dir / f"{image.stem}-{k + 1}.spec.json").write_text(
                json.dumps(got.spec.model_dump(), ensure_ascii=False, indent=1), encoding="utf-8")
            rows.append(row)
            head = f"{name} 第 {k + 1} 遍（{row['秒']} 秒）："
            if not got.ok:
                print(head + f"没读成——{got.said}", flush=True)
            elif truth is not None:
                print(head + f"真值 {row['真值']} 格，读对 {row['读对']}、读错 {row['读错']}、漏读 {row['漏读']}、多读 {row['多读']}；"
                      f"重画：{row['重画']}", flush=True)
                for line in row["不一样的格"][:12]:
                    print("    " + line)
            else:
                print(head + f"读出 {row['读出的格']} 格，待核 {row['待核']}", flush=True)
            for line in row["要注意的"][:6]:
                print("    注意：" + line)
    with (out_dir / "结果.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    scored = [r for r in rows if "真值" in r]
    if scored:
        total = {k: sum(r[k] for r in scored) for k in ("真值", "读对", "读错", "漏读", "多读")}
        same = sum(1 for r in scored if r.get("重画") == "一样")
        print(f"\n合计：{len(rows)} 次读图，{sum(1 for r in rows if r['读成了'])} 次读成；有真值的 {len(scored)} 次——"
              f"{total['真值']} 格里读对 {total['读对']}、读错 {total['读错']}、漏读 {total['漏读']}、多读 {total['多读']}；"
              f"重画出来和原来一样的 {same} 次。")
    if mdf.TAPE is not None:
        for line in mdf.tally_lines(mdf.tally(mdf.TAPE.since(0))):
            print(line)
    print(f"结果在 {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
