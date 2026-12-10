"""量第四步「认不出时让模型读这张图的约定」：真模型、沙箱、图纸组的真图纸（2026-11-28）。

    python tools/measure_dwg_conventions.py                  # 改写过写法的几张 + 程序读不出的那几张 + 有小图没玻璃的那几张
    python tools/measure_dwg_conventions.py --only 卢旺达 --repeat 2

怎么量（零改动地量不出来：图纸组 35 张程序都读对了，没有一张「认不出」）：
- **改写法**（`CASES`）：把图纸组里几张图上的写法照一家没见过的绘图室改掉（属性 tag 换名、编号换样子、一条字换写法），
  标准照同样的改法改；程序自己必然认不出，看模型 + 程序核过之后读回来对不对。同一家的两张（卢旺达第一批 / 第二批、
  哈尔滨两张）先学前一张、后一张不问模型——看记下的读法能不能零模型读对同一家的另一张。
- **程序读不出的**（`blank` 的那几张，北创鱼缸、S1 立面图…）：问了之后不许多认（标准里没有的编号一个都不许出来）。
- **有小图、没玻璃的**（参数化加工图、组框图）：问了之后同样不许多认（`--no-sheets` 跳过它们）。

全程沙箱（`measure_doc_fill._sandbox`：数据盘、公司库、云存储一个字节不碰），模型配置只认测试那把 key（`llm.test.yaml`）；
「AI 规矩」那几条交进沙箱里的库。改写过的图纸落沙箱目录，跑完删。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "tools"))


def _rename_tags(mapping: dict):
    def fn(doc):
        for block in doc.blocks:
            for e in block:
                if e.dxftype() == "ATTDEF" and str(e.dxf.tag) in mapping:
                    e.dxf.tag = mapping[str(e.dxf.tag)]
        for layout in doc.layouts:
            for e in layout:
                if e.dxftype() == "INSERT":
                    for a in e.attribs:
                        if str(a.dxf.tag) in mapping:
                            a.dxf.tag = mapping[str(a.dxf.tag)]
    return fn


def _rewrite_texts(sub):
    """图上每一条字（TEXT / MTEXT / 块属性的值，块定义里的也算）照 `sub` 改。"""
    def one(e):
        t = e.dxftype()
        if t == "MTEXT":
            e.text = sub(e.text)
        elif t in ("TEXT", "ATTRIB"):
            e.dxf.text = sub(str(e.dxf.text or ""))

    def fn(doc):
        for block in doc.blocks:
            for e in block:
                one(e)
        for layout in doc.layouts:
            for e in layout:
                one(e)
                if e.dxftype() == "INSERT":
                    for a in e.attribs:
                        one(a)
    return fn


_PY = (re.compile(r"\bpy-(\w+)"), r"门玻\1")
_BL = (re.compile(r"\bBL-(\d+)"), r"玻\1")
_NL = (re.compile(r"^\s*(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)\((NL-\d+)\)\s*$"), r"\3 W\1 H\2")
_RW_TAGS = {"编号": "PANEL_ID", "材料名称": "SPEC", "加工图号": "DWG"}

#: 改写法的那几张：(图纸组里的文件夹名开头, 改图, 改标准里编号的写法, 说明)
CASES = [
    ("07", _rename_tags(_RW_TAGS), None, "块属性 tag 换名（编号 → PANEL_ID…），学"),
    ("06", _rename_tags(_RW_TAGS), None, "同一家的另一张：照记下的读法读，不问模型"),
    ("05", _rewrite_texts(lambda s: _NL[0].sub(_NL[1], s)), None, "一条字换写法（1784x1151.25(NL-04) → NL-04 W1784 H1151.25），学"),
    ("08", _rewrite_texts(lambda s: _PY[0].sub(_PY[1], s)), lambda k: _PY[0].sub(_PY[1], k), "编号换样子（py-1 → 门玻1），学"),
    ("09", _rewrite_texts(lambda s: _BL[0].sub(_BL[1], s)), lambda k: _BL[0].sub(_BL[1], k), "编号换样子（BL-01 → 玻01，图上有小图），学"),
    ("10", _rewrite_texts(lambda s: _BL[0].sub(_BL[1], s)), lambda k: _BL[0].sub(_BL[1], k), "同一家的另一张：照记下的读法读"),
]


def _std_renamed(std: dict, fn) -> dict:
    if fn is None:
        return std
    out = json.loads(json.dumps(std, ensure_ascii=False))
    if isinstance(out.get("玻璃"), dict):
        out["玻璃"] = {fn(k): v for k, v in out["玻璃"].items()}
    out["已知不稳"] = [re.sub(r"(?<=:).*$", lambda m: fn(m.group(0)), k) for k in out.get("已知不稳") or []]
    return out


def _verdict(df, ones, std) -> tuple[str, list[str]]:
    items = df.check(df.facts_of_ones(ones), std)
    return df.verdict(items), [f"{i.key}：{i.detail}" for i in items if i.verdict != df.OK]


def _spy(convention_learn, conventions):
    """记下模型答的原文与程序核的结果（量法要看为什么没收）。"""
    seen = {"answer": None, "dropped": [], "kept": []}
    real_ask, real_check = convention_learn.ask, conventions.check

    def ask(census, **kw):
        obj, why = real_ask(census, **kw)
        seen["answer"] = obj if obj is not None else why
        return obj, why

    def check(obj, census, params=None):
        got = real_check(obj, census, params)
        seen["dropped"] = list(got.dropped)
        seen["kept"] = [p.params for p in got.parts]
        return got

    convention_learn.ask = ask
    conventions.check = check
    return seen


def run_once(df, folders, *, only: str, probe_sheets: bool) -> dict:
    import ezdxf

    import measure_doc_fill as mdf
    from bll.dwg import convention_learn, conventions
    from bll.formats import drawing_sheets as ds
    from bll.store import db

    sandbox = mdf._sandbox(source_first=False)                  # noqa: SLF001 - 量法共用那一份沙箱
    seen = _spy(convention_learn, conventions)
    conn = db.connect()
    tally = {"对": 0, "已知": 0, "错": 0}
    rows: list[dict] = []
    try:
        def learn_one(name: str, path: Path, std: dict, note: str) -> None:
            seen.update(answer=None, dropped=[], kept=[])
            t0 = time.time()
            ones = ds._read_all([path])                         # noqa: SLF001
            r = ones[0].read
            had = list(r.conventions)
            v0, _bad0 = _verdict(df, ones, std)
            learned = None
            if conventions.blank(r):
                learned = convention_learn.learn(r, r.ezdoc, name=path.name, conn=conn)
            v1, bad1 = _verdict(df, ones, std)
            for o in ones:
                o.read.ezdoc = None
            tally[v1] = tally.get(v1, 0) + 1
            src = ("记下的读法" if had else ("模型" if learned is not None and learned.used else "—"))
            row = {"图": name, "说明": note, "改写之后程序自己": v0, "最后": v1, "读法从哪儿来": src,
                   "用上的": (had or (learned.used if learned else [])), "交进 AI 规矩": learned.saved if learned else [],
                   "模型答的": seen["answer"], "核下来收的": seen["kept"], "没收的": seen["dropped"],
                   "不对的": bad1, "秒": round(time.time() - t0, 1)}
            rows.append(row)
            print(f"{v1:2}  {name}  （{note}；改写之后程序自己：{v0}；读法：{src}；{row['秒']} 秒）", flush=True)
            for b in bad1[:6]:
                print(f"      ~ {b}")
            for u in row["用上的"]:
                print(f"      用上：{u}")
            for s in row["交进 AI 规矩"]:
                print(f"      交了：{s}")
            for d in seen["dropped"][:6]:
                print(f"      没收：{d}")

        cases_dir = sandbox / "cases"
        for prefix, change, rename, note in CASES:
            folder = next((f for f in folders if f.name.startswith(prefix + "-")), None)
            if folder is None or (only and only not in folder.name):
                continue
            doc = ezdxf.readfile(str(folder / df.DRAWING_NAME))
            change(doc)
            dst = cases_dir / folder.name / "改写.dxf"
            dst.parent.mkdir(parents=True, exist_ok=True)
            doc.saveas(dst)
            learn_one(folder.name, dst, _std_renamed(df.load_standard(folder) or {}, rename), note)
        for folder in folders:
            if only and only not in folder.name:
                continue
            ones = ds._read_all([folder / df.DRAWING_NAME])     # noqa: SLF001
            r = ones[0].read
            blank = conventions.blank(r)
            sheets = bool(r.sheets is not None and r.sheets.sheets)
            for o in ones:
                o.read.ezdoc = None
            if blank and (probe_sheets or not sheets):
                learn_one(folder.name, folder / df.DRAWING_NAME, df.load_standard(folder) or {},
                          "程序读不出玻璃的原图" + ("（有小图）" if sheets else ""))
    finally:
        conn.close()
    tape = getattr(mdf, "TAPE", None)
    total = mdf.tally(tape.rows)["合计"] if tape is not None else {}
    cost = (f"调了 {total.get('调用', 0)} 次模型、输入 {total.get('输入token', 0)} / 输出 {total.get('输出token', 0)} token、"
            f"约 {total.get('估算元', 0)} 元") if total else ""
    return {"沙箱": str(sandbox), "逐张": rows, "合计": tally, "用量": cost}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="量「认不出时让模型读这张图的约定」")
    ap.add_argument("--only", default="", help="只跑文件夹名里带这几个字的")
    ap.add_argument("--repeat", type=int, default=1, help="连跑几遍（每一遍一个新沙箱，记下的读法不带过去）")
    ap.add_argument("--no-sheets", action="store_true", help="跳过有小图、没玻璃的那几张原图")
    ap.add_argument("--json", default="", help="逐张结果写进这个文件")
    args = ap.parse_args(argv)

    import drawing_facts as df

    folders = [d for d in sorted(df.corpus_root().iterdir()) if d.is_dir() and (d / df.DRAWING_NAME).is_file()]
    if not folders:
        print("本机没有图纸组（docs/图纸组/）。")
        return 1
    import shutil

    import bll.config as cfg_mod

    real_root = cfg_mod._data_root                        # noqa: SLF001 - 每一遍从真数据盘读测试那把 key，再换沙箱
    runs = []
    for i in range(max(1, args.repeat)):
        print(f"\n== 第 {i + 1} 遍", flush=True)
        cfg_mod._data_root = real_root                     # noqa: SLF001
        got = run_once(df, folders, only=args.only, probe_sheets=not args.no_sheets)
        shutil.rmtree(got["沙箱"], ignore_errors=True)
        print(f"== 第 {i + 1} 遍：" + "、".join(f"{k} {v}" for k, v in got["合计"].items()) + (f"；{got['用量']}" if got["用量"] else ""))
        runs.append(got)
    if args.json:
        Path(args.json).write_text(json.dumps(runs, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
