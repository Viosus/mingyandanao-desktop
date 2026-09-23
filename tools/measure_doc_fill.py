"""量一量「模型到底守住了哪几条规矩」——**真跑，打真模型，不进 pytest**。

由来（2026-09-23）：用户报「转格式功能规则太多，qwen3.8 忘记规则」。查那件事时发现一个
更基础的问题——**这件事今天量不出来**。全套测试把模型钉成 mock（`tests/conftest.py` 的
`_never_call_the_real_model`），`tools/` 下没有一个真跑脚本，而 `samples/` 里能当合同用的
那几份**一份参考答案都没有**。于是每一次 prompt 改动的收益都只能凭感觉：人看一眼产物，
说一句「好像还是忘」。

这个脚本把它变成能数的东西：拿手上有人工真值的那几份单据跑真模型，逐格对答案，报一个分数。

**为什么不能进 pytest**：它打真模型、要钱、要几十秒到几分钟一份，而且结果随模型版本浮动。
测试要的是确定性；这个要的是可比较的数。两回事。

用法
----
    .venv\\Scripts\\python.exe tools\\measure_doc_fill.py            # 跑全部样本
    .venv\\Scripts\\python.exe tools\\measure_doc_fill.py --case 青岛沐鑫
    .venv\\Scripts\\python.exe tools\\measure_doc_fill.py --repeat 3  # 同一份跑三遍看稳不稳
    .venv\\Scripts\\python.exe tools\\measure_doc_fill.py --no-verify # 关掉落地前逐格核对再跑

每跑一次把结果追加到 `<data_root>/转格式基准.jsonl`，所以改完 prompt 再跑一遍就能和上一次比。

真值从哪来（`CASES`）
--------------------
全部取自 CLAUDE.md 里逐条留过档的实跑记录与厂里真开出去的那几份单据。**只写我们真的核对过
的那几格**——没核对过的宁可不写，也不要拿「这次模型给了什么」当答案（那是拿模型的输出
当真值，量出来永远 100 分）。

**加新样本的规矩**：真值必须来自人工开出去的那份单据或 CLAUDE.md 的实测留档，
并在 `truth_from` 里写清出处。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "samples"


#: 每个样本：要转成哪种单据、放哪几份文件、哪几格有人工真值。
#: 真值的比法：`~` 开头 = 数字按 1% 容差比；别的 = 逐字相等（先去掉首尾空白）。
CASES = [
    {
        "name": "青岛沐鑫",
        "layout": "contract",
        "files": ["下单资料-青岛沐鑫家居9.16.pdf"],
        "truth_from": "CLAUDE.md 2026-09-18 那条真跑留档（qwen3.8-flash 9.7 秒出的那一份，"
                      "逐项与原件吻合）",
        "truth": {
            "order_date": "2026 年 09月 16日",
            "items[0].glass_no": "C001",
            "items[0].width_mm": "~6451",
            "items[0].height_mm": "~1782",
            "items[0].qty": "~2",
            "items[0].area_m2": "~22.9914",
            "items[0].unit_price": "~700",
            "items[0].amount": "~16093.98",
        },
        #: 原件上本来就没有的格子：**必须空着**。填了就是编数（铁律 3），比填错还糟
        "must_be_empty": ["contract_no", "deposit"],
    },
    {
        "name": "金昌达",
        "layout": "contract",
        "files": ["26.8.17金昌达合同带料钢均质夹胶.pdf"],
        "truth_from": "CLAUDE.md 2026-09-17 那条真跑留档（13.9 秒，合同号 / 需方 / 订货交货时间 / "
                      "加工要求整栏 / 提货方式的勾 / 合计 93395.15 全对）",
        "truth": {
            "contract_no": "20260818051-1",
            "total_amount": "~93395.15",
        },
        "must_be_empty": [],
    },
    {
        "name": "冠鲁两份",
        "layout": "contract",
        "files": ["26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls",
                  "26.8.13山东冠鲁歇甲城料单带单价.xls"],
        "truth_from": "CLAUDE.md 2026-09-15 核对那条留档（Σ价档+附加 = 622384.45 = 合同合计、"
                      "定金 19000 + 余款 603384.45 自洽、合计面积 1283.86㎡）",
        "truth": {
            "total_amount": "~622384.45",
            "deposit": "~19000",
        },
        "must_be_empty": [],
    },
]


def _dig(data: dict, path: str):
    """`items[0].area_m2` 这种路径取值。取不到返回 None。"""
    cur = data
    for part in path.split("."):
        if "[" in part:
            key, _, idx = part.partition("[")
            cur = (cur or {}).get(key) or []
            try:
                cur = cur[int(idx.rstrip("]"))]
            except (IndexError, ValueError):
                return None
        else:
            cur = (cur or {}).get(part) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return cur


def _matches(got, want: str) -> bool:
    if want.startswith("~"):
        try:
            a, b = float(str(got).replace(",", "")), float(want[1:])
        except (TypeError, ValueError):
            return False
        return abs(a - b) <= max(0.01, abs(b) * 0.01)
    return str(got if got is not None else "").strip() == want.strip()


def run_case(case: dict, *, verify: bool) -> dict:
    """跑一份，回一条结果。**不抛**——一份崩了别把整轮毁掉。"""
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import read_contents

    paths = [SAMPLES / f for f in case["files"]]
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        return {"样本": case["name"], "跳过": f"samples 里没有：{'、'.join(missing)}"}

    cfg = None if verify else {"verify": {"enabled": False}}
    t0 = time.perf_counter()
    content = read_contents([str(p) for p in paths])
    form = fill_doc_form(content, case["layout"], cfg=cfg)
    seconds = round(time.perf_counter() - t0, 1)

    if not form.ok:
        return {"样本": case["name"], "秒": seconds, "没出来": form.note}

    hit, miss = [], []
    for path, want in case["truth"].items():
        got = _dig(form.data, path)
        if got is None:
            got = form.values.get(path)
        (hit if _matches(got, want) else miss).append(
            {"格": path, "要的": want, "给的": got})
    wrongly_filled = [k for k in case["must_be_empty"]
                      if str(form.values.get(k) or form.data.get(k) or "").strip()]
    return {
        "样本": case["name"],
        "秒": seconds,
        "对": len(hit),
        "错": len(miss),
        "错在哪": miss,
        "本该空着却填了": wrongly_filled,
        "逐片行数": len(form.data.get("items") or []),
        "提示条": [f for f in form.flags][:8],
        "真值出处": case["truth_from"],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="量一量模型守住了哪几条规矩（真跑，打真模型）")
    ap.add_argument("--case", default="", help="只跑名字里含这几个字的样本")
    ap.add_argument("--repeat", type=int, default=1, help="同一份跑几遍（看稳不稳）")
    ap.add_argument("--no-verify", action="store_true", help="关掉落地前逐格核对再跑（做对照）")
    args = ap.parse_args()

    from bll.ai.llm_client import llm_ready, load_llm_config

    cfg = load_llm_config() or {}
    if cfg.get("mock"):
        print("现在是 mock 模式，量不出真东西。把 llm.yaml 的 mock 关掉再跑。")
        return 2
    if not llm_ready(cfg):
        print("模型不可用：llm.yaml 的 text 段没配好（base_url / model / api_key）。")
        return 2

    cases = [c for c in CASES if not args.case or args.case in c["name"]]
    if not cases:
        print(f"没有名字含「{args.case}」的样本。有的是：" + "、".join(c["name"] for c in CASES))
        return 2

    rows = []
    for case in cases:
        for i in range(max(1, args.repeat)):
            print(f"跑 {case['name']}" + (f"（第 {i + 1} 遍）" if args.repeat > 1 else "") + " …",
                  flush=True)
            row = run_case(case, verify=not args.no_verify)
            row["逐格核对"] = "关" if args.no_verify else "开"
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False, indent=1))

    total_hit = sum(r.get("对", 0) for r in rows)
    total = total_hit + sum(r.get("错", 0) for r in rows)
    bad = sum(len(r.get("本该空着却填了") or []) for r in rows)
    print(f"\n合计：真值 {total} 格里对了 {total_hit} 格"
          + (f"；另有 {bad} 格本该空着却填了（那是编数，比填错还糟）" if bad else ""))

    try:
        from bll import clock
        from bll.config import data_root

        root = data_root()
        if root.is_dir():
            out = root / "转格式基准.jsonl"
            with open(out, "a", encoding="utf-8-sig", newline="\n") as f:
                for row in rows:
                    f.write(json.dumps({"时间": clock.now_str(), **row}, ensure_ascii=False) + "\n")
            print(f"已追加到 {out}（改完 prompt 再跑一遍就能和这次比）")
    except Exception as exc:  # noqa: BLE001 - 记不下来不影响这一轮的结论
        print(f"（结果没记下来：{exc!r}）")
    return 0 if total_hit == total and not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
