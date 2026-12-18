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
    .venv\\Scripts\\python.exe tools\\measure_doc_fill.py --sandbox --repeat 3                 # 真数据盘一个字节不写
    .venv\\Scripts\\python.exe tools\\measure_doc_fill.py --sandbox --source-first --repeat 3  # A/B：原文在前

每跑一次把结果追加到 `<data_root>/转格式基准.jsonl`，所以改完 prompt 再跑一遍就能和上一次比。
`--sandbox`（2026-10-24）：data_root 换成临时目录，规则快照与本厂资料复制进去、模型配置只读进内存，
回执与这份基准都落在沙箱里（跑完打印目录）——验证动作不许往真数据盘写（memory 与 CLAUDE.md 反复记的那条）。
**模型配置只认 `<data_root>/config/llm.test.yaml`**（测试那把 key，与下发给所有公司的 `llm.yaml` 分开记账，
2026-10-24 用户拍板）；没有就停，`--shared-key` 明说才用下发的那把。
**本厂资料与规则快照一律是测试那一家的**（`TEST_COMPANY`，2026-11-17 用户：「所有的测试以锦绣前程这边的结果为准」）：
这台电脑登录着哪一家都一样——数据盘正配着它就用数据盘上的并刷新留底 `docs/比对组/测试用本厂资料/`，配着别家就用留底，
留底也没有就停；`--any-company` 明说才照数据盘上现在这一家的跑（那几行评测闸门不认）。

真值从哪来（`CASES`）
--------------------
全部取自 CLAUDE.md 里逐条留过档的实跑记录与厂里真开出去的那几份单据。**只写我们真的核对过
的那几格**——没核对过的宁可不写，也不要拿「这次模型给了什么」当答案（那是拿模型的输出
当真值，量出来永远 100 分）。

**加新样本的规矩**：真值必须来自人工开出去的那份单据或 CLAUDE.md 的实测留档，
并在 `truth_from` 里写清出处。

逐条规矩（2026-09-28 补，`RULES`）
--------------------------------
真值格子只回答「数对不对」，回答不了「哪一条规矩被忘了」。`RULES` 按转换规则逐条查
（2026-09-30 起它们是 AI 规则库里的规则页，随包的在 `config/prompt_knowledge_rules.md`），每条分两栏报：

- **模型守住了没有**：查的是模型**原样交回**的那份 JSON。落地前那道闸门会**就地**清格子
  （`FormResult.raw` 与闸门处理的是同一个对象），所以这里截下 `_ask` 交回那一刻的深拷贝；
- **产物上还错着没有**：查的是 `FormResult` 里最后要印的那一份。

两栏不一样 = 模型忘了、程序兜住了；两栏都错 = 漏到产物上了。前者说明这条已经不必靠提示词，
后者才是要动手的。**只查确定性的东西**（逐字、正则、有没有出现某个词），不让模型自评。

`--no-verify` 原先把一份只含 `verify` 的字典当 `cfg` 传进 `fill_doc_form`，而那个 `cfg` 在
`_ask` 里是**模型配置**——对照跑法会直接连不上模型（这个脚本 2026-09-28 之前一次都没真跑过）。
现在改成把闸门换成「不查、原样放行」，模型配置照常现读。
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import tempfile
import re
import sys
import time
from dataclasses import dataclass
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
            # 2026-10-16 起合同的订货时间填开单当天（本厂资料 `contract_wording.order_date_today`，用户拍板）：
            # 原件写的 09-16 不再是真值，「@today」= 跑的那一天（`ai_form._issue_day`）
            "order_date": "@today",
            "items[0].glass_no": "C001",
            "items[0].width_mm": "~6451",
            "items[0].height_mm": "~1782",
            "items[0].qty": "~2",
            "items[0].area_m2": "~22.9914",
            "items[0].unit_price": "~700",
            "items[0].amount": "~16093.98",
        },
        #: 原件上本来就没有的格子：**必须空着**。填了就是编数（铁律 3），比填错还糟。
        #: 合同号不在这里比了（2026-10-23 只用订单号：那一格由程序填这一单的订单号，不问模型）
        "must_be_empty": ["deposit"],
    },
    {
        "name": "金昌达",
        "layout": "contract",
        "files": ["26.8.17金昌达合同带料钢均质夹胶.pdf"],
        "truth_from": "CLAUDE.md 2026-09-17 那条真跑留档（13.9 秒，合同号 / 需方 / 订货交货时间 / "
                      "加工要求整栏 / 提货方式的勾 / 合计 93395.15 全对）",
        "truth": {
            # 合同号不再是真值（2026-10-23：纸面合同上的合同号不读，那一格程序填订单号）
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
            # 料单 75 行 0 行跳过（2026-09-15 留档）；其中 BL-503 / BL-504 各写了两遍，
            # 合同那一档的面积正是含重复的——所以明细也该是 75 行。`#items` = 逐片明细的行数
            "#items": "~75",
        },
        "must_be_empty": [],
    },
    # ---- 2026-10-06 加：上下文遗忘那几处（计划 wobbly-popping-storm 第 0 段）----
    # 不对人工真值，对的是「人这一次明确交代的东西，走到最后还在不在」：临时信息改的那几格、
    # 只在照片上的编号、只在临时信息里出现的客户名该带上的那条规则。
    {
        "name": "遗忘A·临时信息改格",
        "layout": "contract",
        "files": ["26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls",
                  "26.8.13山东冠鲁歇甲城料单带单价.xls"],
        "notes": "交货时间：2026 年 10月 08日\n需方电话：0531-88886666",
        "truth_from": "临时信息是人这一次写的，冲突时以它为准（2026-10-05 拍板）",
        "truth": {},
        "must_be_empty": [],
        #: 临时信息给的格：填表时、复查后、产物上三处各比一次
        "notes_truth": {"delivery_date": "2026 年 10月 08日", "customer_tel": "0531-88886666"},
    },
    {
        "name": "遗忘B·图纸加照片",
        "layout": "contract",
        "files": ["玻璃编号图.dxf"],
        "make_files": ["photo_table"],
        "truth_from": "照片是程序现画的（_make_photo_table），上面只有 ZZ-901 / ZZ-902 两行",
        "truth": {},
        "must_be_empty": [],
        #: 填表那一次的提示词里必须出现的字（照片上抄出来的东西有没有走到填表那一步）
        "prompt_must_contain": ["ZZ-901", "ZZ-902"],
    },
    {
        "name": "遗忘C·长件加临时信息客户",
        "layout": "contract",
        "files": ["26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls",
                  "26.8.13山东冠鲁歇甲城料单带单价.xls"],
        "make_files": ["long_filler"],
        "notes": "需方：测试客户甲有限公司\n交货时间：2026 年 10月 08日",
        # 原先还塞一条只认「测试客户甲」的规则、量「按客户挑规则只看前 2 万字」：2026-10-08 起规则不再按客户挑
        # （`assemble._customer_hit` 对规则恒命中），那一项量的什么都不是，2026-10-14 拿掉。现在只量
        # 临时信息填的那几格过了一段很长的原文之后还在不在
        "truth_from": "临时信息是人这一次写的",
        "truth": {},
        "must_be_empty": [],
        "notes_truth": {"customer": "测试客户甲有限公司", "delivery_date": "2026 年 10月 08日"},
    },
]

def _make_photo_table(folder: Path) -> Path:
    """现画一张「料单照片」：两行只在这张图上有的编号。不用中文字（不依赖字体）。"""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1400, 520), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 44)
    except OSError:
        font = ImageFont.load_default()
    rows = [("No.", "W (mm)", "H (mm)", "Qty"), ("ZZ-901", "1200", "800", "2"),
            ("ZZ-902", "1500", "900", "1")]
    for r, row in enumerate(rows):
        y = 60 + r * 130
        for c, cell in enumerate(row):
            x = 60 + c * 330
            draw.rectangle([x - 20, y - 20, x + 310, y + 90], outline="black", width=3)
            draw.text((x, y), cell, fill="black", font=font)
    path = folder / "料单照片.jpg"
    img.save(path, quality=92)
    return path


def _make_long_filler(folder: Path) -> Path:
    """现写一份不带数字的长说明（约 3 万字），把总长推过「按客户挑规则」的 2 万字与复查的 3 万字。"""
    lines = []
    for i in range(700):
        lines.append("施工说明：玻璃运输与存放应避免雨淋与暴晒，安装前逐片检查边部有无崩边与划伤，"
                     "发现异常及时与供方联系确认后再处理。")
    path = folder / "施工说明.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


_MAKERS = {"photo_table": _make_photo_table, "long_filler": _make_long_filler}


# ---------------------------------------------------------------- 每次调模型花了多少（2026-11-15）
#
# 用户问「百炼的欠费都是在哪里花的 token？」——查下来转格式这一路的 token 数从没记过，只能按字数估；用户「可以做」
# 之后：沙箱真跑接上 `llm_client` 的用量回调，每真发一次请求记一行进沙箱里的 `模型调用记录.log`（`UsageTape`），
# 每一份样本 / 每一组比对组的结果里带一段「用量」（`tally`），跑完再打一个合计。

#: 沙箱里逐次记用量的回执（jsonl，一次请求一行）
CALL_LOG_NAME = "模型调用记录.log"

#: 元 / 百万 token（输入, 输出）。**只用来估**：2026-10-25 查百炼价格页记下的（CLAUDE.md「deepseek-v4.1-flash 适用场景
#: 调查」那条），没算命中缓存的折扣、没算按输入长短分段的价；准的数只在百炼控制台「费用中心 · 账单详情」。
#: 不在这张表上的模型只报 token、不估钱
PRICES = {
    # qwen4-max（2026-11-17 换上）：北京的人民币价没查到，按国际站报价「比 qwen3.8-max 两头都便宜 25%」（$1.50 / $4.50 对
    # $2.00 / $6.00）照 qwen3.8-max 那一行推的，没核过控制台
    "qwen4-max": (9.0, 27.0),
    "qwen3.8-max": (12.0, 36.0),
    "qwen3.8-flash": (0.8, 2.7),
    "kimi-k3": (20.0, 100.0),
    "deepseek-v4.1-flash": (2.0, 8.0),
    # 黄金集的 Claude 对照（2026-12-14，`tools/claude_backend.py`）：Anthropic 报价 $8 / $40，按 7.2 元一美元折的，只是估；
    # 思考链的 token 算在输出里。准的数在 Anthropic 控制台的用量页。
    "claude-fable-5-2": (57.6, 288.0),
}


def _int(value) -> int | None:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None


def call_row(event: dict) -> dict:
    """`llm_client` 的一份用量事件 → 记进回执的那一行（只记数与名字，不记提示词与回答）。"""
    from bll import clock

    usage = event.get("usage") or {}
    details = usage.get("completion_tokens_details") if isinstance(usage, dict) else None
    cached = usage.get("prompt_tokens_details") if isinstance(usage, dict) else None
    row = {
        "时间": clock.now_str(),
        "种类": {"embed": "向量", "parsex": "文档解析"}.get(event.get("kind"))
                or ("看图" if event.get("vision") else "文字"),
        "模型": event.get("model") or "",
        "秒": event.get("seconds"),
        "结束": event.get("finish") or "",
    }
    pin, pout = _int(usage.get("prompt_tokens")), _int(usage.get("completion_tokens"))
    if _int(usage.get("pages")) is not None:
        row["页数"] = _int(usage.get("pages"))           # ParseX 按页计，不是 token（单价不在 PRICES 里，不估钱）
    elif pin is not None or pout is not None:
        row["输入token"] = pin or 0
        row["输出token"] = pout or 0
        if isinstance(details, dict) and _int(details.get("reasoning_tokens")):
            row["思考token"] = _int(details.get("reasoning_tokens"))
        if isinstance(cached, dict) and _int(cached.get("cached_tokens")) is not None:
            row["命中缓存token"] = _int(cached.get("cached_tokens"))
        price = PRICES.get(row["模型"])
        if price:
            row["估算元"] = round(((pin or 0) * price[0] + (pout or 0) * price[1]) / 1e6, 4)
    else:
        row["用量"] = "平台没报"
    if event.get("finish") == "error":
        row["状态码"] = event.get("status") or 0
        if event.get("code"):
            row["错误码"] = event.get("code")
    return row


class UsageTape:
    """接在 `llm_client.add_usage_listener` 上：每一次请求记一行，内存里留一份、`path` 给了就同时追加进那份回执。
    回调会在填表两遍并着跑的几条线程上被叫，所以加锁。写不下去只打一行，绝不抛（记账不许把真跑弄失败）。"""

    def __init__(self, path: Path | None = None) -> None:
        import threading

        self.path = path
        self.rows: list[dict] = []
        self._lock = threading.Lock()

    def __call__(self, event: dict) -> None:
        row = call_row(event)
        with self._lock:
            self.rows.append(row)
            if self.path is None:
                return
            try:
                with open(self.path, "a", encoding="utf-8-sig", newline="\n") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError as exc:
                print(f"（{self.path.name} 记不下来：{exc!r}）", file=sys.stderr, flush=True)

    def mark(self) -> int:
        with self._lock:
            return len(self.rows)

    def since(self, mark: int) -> list[dict]:
        with self._lock:
            return list(self.rows[mark:])


#: `_sandbox` 接上的那一卷（不在沙箱里跑时 `main` 也接一卷只记内存的）
TAPE: UsageTape | None = None


def tally(rows: list[dict]) -> dict:
    """几行调用记录 → 按模型合计：调用几次、没成几次、看图几次、输入 / 输出 token、没报用量几次、估算多少元。
    有一次没报用量，估算的钱就是少算了的（照实写在「没报用量」里，不当 0 补）。"""
    models: dict[str, dict] = {}
    for row in rows:
        m = models.setdefault(row.get("模型") or "（没写模型）", {
            "调用": 0, "没成": 0, "看图": 0, "输入token": 0, "输出token": 0, "没报用量": 0, "估算元": 0.0})
        m["调用"] += 1
        if row.get("结束") == "error":
            m["没成"] += 1
            why = row.get("错误码") or (f"HTTP {row['状态码']}" if row.get("状态码") else "连不上")
            reasons = m.setdefault("没成原因", {})
            reasons[why] = reasons.get(why, 0) + 1
        m["看图"] += row.get("种类") == "看图"
        if "输入token" in row:
            m["输入token"] += int(row.get("输入token") or 0)
            m["输出token"] += int(row.get("输出token") or 0)
        elif "页数" in row:
            m["页数"] = m.get("页数", 0) + int(row.get("页数") or 0)
        elif row.get("结束") != "error":
            m["没报用量"] += 1
        if row.get("估算元") is not None:
            m["估算元"] += float(row["估算元"])
    for name, m in models.items():
        m["估算元"] = round(m["估算元"], 2) if name in PRICES else None
    total = {k: sum(int(m[k]) for m in models.values())
             for k in ("调用", "没成", "看图", "输入token", "输出token", "没报用量")}
    priced = [m["估算元"] for m in models.values() if m["估算元"] is not None]
    total["估算元"] = round(sum(priced), 2)
    total["有模型没单价"] = any(m["估算元"] is None for m in models.values())
    return {"合计": total, "按模型": models}


def tally_lines(t: dict) -> list[str]:
    """`tally` 的结果 → 几行给人看的字。"""
    out = []
    for name, m in sorted((t.get("按模型") or {}).items(), key=lambda kv: -(kv[1]["估算元"] or 0)):
        bits = [f"{m['调用']} 次" + (f"（看图 {m['看图']}）" if m["看图"] else "")]
        if "页数" in m:
            bits.append(f"{m['页数']} 页")
        if m["输入token"] or m["输出token"] or "页数" not in m:
            bits.append(f"输入 {m['输入token']:,} / 输出 {m['输出token']:,} token")
        if m["没成"]:
            why = "、".join(f"{k} {v}" for k, v in sorted((m.get("没成原因") or {}).items(), key=lambda kv: -kv[1]))
            bits.append(f"没成 {m['没成']} 次" + (f"（{why}）" if why else ""))
        if m["没报用量"]:
            bits.append(f"{m['没报用量']} 次平台没报用量")
        bits.append(f"约 {m['估算元']} 元" if m["估算元"] is not None else "没单价、不估钱")
        out.append(f"{name}：" + "，".join(bits))
    tot = t.get("合计") or {}
    if tot.get("调用"):
        out.append(f"合计：{tot['调用']} 次，约 {tot['估算元']} 元"
                   + ("（有模型没单价，没算进去）" if tot.get("有模型没单价") else "")
                   + "；按 2026-10-25 的单价估，没算缓存折扣，准的看百炼控制台费用中心")
    return out


#: 真跑测试用的模型配置（2026-10-24 用户拍板「测试全部走 jxqc 的 api key，这条要写进配置文件」）：与下发给所有公司的
#: `llm.yaml` 分开记账，形状一样，放在数据盘同一个目录。量法、探针、对比一律只认它；没有这份就停，不悄悄用下发的那把
TEST_LLM_NAME = "llm.test.yaml"

#: 真跑测试按哪一家的本厂资料与规则算（2026-11-17 用户：「所有的测试以锦绣前程这边的结果为准」）：样本、比对组、人工真值
#: 全是这一家的单据。2026-11-15 公司分家之后，开发机登录到别家时数据盘上的 company.yaml 与规则快照跟着换家，照那一份
#: 转出来的固定话术、订货时间、最低计费面积、规则都不一样，和以前的结果没法比（11-16 晚开发机登录到测试版，比对组当场
#: 多出一批假差异）。`tools/eval_gate.TEST_COMPANY` 是同一个值（用例钉着两份相等）
TEST_COMPANY = "jxqc"
#: 这一家的本厂资料与规则快照留底（`docs/比对组/` 整个 gitignore，跟着真实单据走）：数据盘正配着这一家时两份比新旧，
#: 数据盘上的新才用它、顺手刷成它，留底的新就用留底（`_keep_pin`）；配着别家（或单机）时用留底，它也没有就停下——
#: 不悄悄拿别家的顶上（`--any-company` 明说才照数据盘上现在这一家的跑）
TEST_PROFILE_DIR = ROOT / "docs" / "比对组" / "测试用本厂资料"
#: 这一轮沙箱里用的是哪一家的本厂资料与规则（`_sandbox` 记下，写进基准的每一行，评测闸门只认测试那一家的）
MATERIALS = ""


def _taken_at(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8-sig")).get("taken_at") or "不知道哪天")
    except (OSError, ValueError, AttributeError):
        return "读不出哪天"


def _real_snapshot(real_root: Path, *, say_missing: bool = True) -> Path | None:
    """真数据盘上这家公司的规则快照：先认按库分开存的那一份（2026-11-15 起），这台电脑还没在新版里连过公司库、
    只有老的那一份 `knowledge/pages.json` 时用老的并说一句（那是 11-15 之前最后一次刷的，`taken_at` 写着哪天）。
    要在把数据盘根换成沙箱**之前**调（按库的短名要读真的库配置，只读、不连库）。"""
    from bll.knowledge import snapshot

    for p, said in ((snapshot.path(), ""), (real_root / "knowledge" / snapshot.FILE_NAME, "（2026-11-15 之前那份，")):
        if p is not None and p.is_file():
            if said:
                print(f"规则快照：{p}{said}{_taken_at(p)} 刷的）", flush=True)
            else:
                print(f"规则快照：{p}", flush=True)
            return p
    if say_missing:
        print("真数据盘上没有规则快照，沙箱里一条公司规则都没有", flush=True)
    return None


def _company_of(path: Path) -> str:
    """这份本厂资料写着是哪一家的（`server_id`）；没写、读不出是空串。"""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, yaml.YAMLError):
        return ""
    return str(data.get("server_id") or "").strip() if isinstance(data, dict) else ""


#: 规则快照里 `taken_at` 的写法（`clock.now_str()`，北京时间）：两份都是这种写法时按字比就是按时间比
_STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")


def _stamp(path: Path) -> str:
    """规则快照是哪一刻刷的（`taken_at`）；不是快照、没写、写法不对都是空串。"""
    try:
        text = json.loads(path.read_text(encoding="utf-8-sig")).get("taken_at")
    except (OSError, ValueError, AttributeError):
        return ""
    return text if isinstance(text, str) and _STAMP_RE.fullmatch(text) else ""


def _pin_is_newer(pin: Path, src: Path) -> tuple[bool, str]:
    """留底比数据盘上那一份新吗，外加一句两边各是什么时候的：两份都写着 `taken_at`（规则快照）比它，
    别的（本厂资料没有这一格）比文件改动时间。"""
    a, b = _stamp(pin), _stamp(src)
    if a and b:
        return a > b, f"留底 {a} 刷的，数据盘上那一份 {b}"
    try:
        newer = pin.stat().st_mtime > src.stat().st_mtime
    except OSError:
        return False, ""
    return newer, "留底的文件改动时间比数据盘上那一份晚"


def _keep_pin(src: Path | None, name: str, *, trust_pin: bool = True) -> Path | None:
    """数据盘正配着测试那一家时，拿它那一份和留底比新旧，交回这一轮用哪一份：数据盘上的新（或内容一样）用它、
    留底刷成它；留底的新就用留底、不拿旧的盖它（`trust_pin` 为假——留底写着是别家的——照旧拿数据盘上的盖）。
    写不进只说一句，不拦这一轮。

    由来（2026-12-08）：仓库 app.yaml 指着的那块数据盘登录 11-23 起就过期了，快照停在 11-25；原先只比内容不比新旧，
    每一轮沙箱真跑都拿它把刚从线上库刷好的留底盖回 11-25 那份，跑的规则跟着回到 11-25。"""
    if src is None:
        return None
    dst = TEST_PROFILE_DIR / name
    try:
        data = src.read_bytes()
        if dst.is_file():
            if dst.read_bytes() == data:
                return src
            newer, said = _pin_is_newer(dst, src)
            if newer and trust_pin:
                print(f"留底比数据盘上的新（{said}），这一轮用留底 {dst}，没拿数据盘上的盖它", flush=True)
                return dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")
        part.write_bytes(data)
        part.replace(dst)
        print(f"留底刷新：{dst}", flush=True)
    except OSError as exc:
        print(f"留底没刷成（{dst}）：{exc}", file=sys.stderr, flush=True)
    return src


def _test_materials(real_root: Path, *, any_company: bool = False) -> tuple[Path | None, Path | None, str]:
    """沙箱里用哪一份本厂资料与规则快照：`(本厂资料, 规则快照, 是哪一家的)`，没有的那一样是 None。
    要在把数据盘根换成沙箱**之前**调（认这台电脑现在配的是哪一家、按库找快照都要读真的配置，只读）。

    一律是测试那一家（`TEST_COMPANY`）的：数据盘正配着它 → 和留底比新旧，用新的那一份，数据盘上的新才顺手刷新留底
    （数据盘上缺的那一样用留底补）；
    配着别家或单机 → 用留底 `TEST_PROFILE_DIR`，缺一样就停下说清。`any_company`（`--any-company`）才照数据盘上
    现在这一家的跑——量别家的规则时用，结果不能和以前的直接比，评测闸门也不认。"""
    import bll.config as cfg_mod
    from bll.knowledge import snapshot

    live_company = real_root / "config" / "company.yaml"
    now = cfg_mod.logged_in_company()
    if any_company:
        print(f"本厂资料与规则：照数据盘上现在这一家的（{now or '单机'}），不是测试那一家（{TEST_COMPANY}）"
              "——结果不能和以前的直接比，评测闸门不认", flush=True)
        if not live_company.is_file():
            print("真数据盘上没有 company.yaml，沙箱里就没有它", flush=True)
        return (live_company if live_company.is_file() else None), _real_snapshot(real_root), (now or "单机")

    pin_company = TEST_PROFILE_DIR / "company.yaml"
    pin_snap = TEST_PROFILE_DIR / snapshot.FILE_NAME
    company = snap = None
    if now == TEST_COMPANY:
        if live_company.is_file() and _company_of(live_company) in ("", TEST_COMPANY):
            company = live_company
        snap = _real_snapshot(real_root, say_missing=False)
        company = _keep_pin(company, pin_company.name,
                            trust_pin=_company_of(pin_company) in ("", TEST_COMPANY))
        snap = _keep_pin(snap, pin_snap.name)
        if company is None and pin_company.is_file():
            company = pin_company
            print(f"本厂资料：数据盘上没有 {TEST_COMPANY} 的 company.yaml，用留底 {pin_company}", flush=True)
        if snap is None and pin_snap.is_file():
            snap = pin_snap
            print(f"规则快照：数据盘上没有，用留底 {pin_snap}（{_taken_at(pin_snap)} 刷的）", flush=True)
        if company is None:
            print("真数据盘上没有 company.yaml，沙箱里就没有它", flush=True)
        if snap is None:
            print("真数据盘上没有规则快照，沙箱里一条公司规则都没有", flush=True)
        return company, snap, TEST_COMPANY

    lacking = [p.name for p in (pin_company, pin_snap) if not p.is_file()]
    if lacking:
        raise SystemExit(f"真跑测试一律按 {TEST_COMPANY} 的本厂资料与规则算，这台电脑现在配的是「{now or '单机'}」，"
                         f"留底 {TEST_PROFILE_DIR} 里又没有 {'、'.join(lacking)}；把那一家的本厂资料（company.yaml）与"
                         f"规则快照（{snapshot.FILE_NAME}）放进去，或者明说 --any-company 照数据盘上现在这一家的跑。")
    whose = _company_of(pin_company)
    if whose not in ("", TEST_COMPANY):
        raise SystemExit(f"留底 {pin_company} 写着是「{whose}」的，不是测试那一家（{TEST_COMPANY}）；换成那一家的再跑。")
    print(f"本厂资料与规则：这台电脑现在配的是「{now or '单机'}」，测试一律按 {TEST_COMPANY} 的算——用留底 "
          f"{TEST_PROFILE_DIR}（规则快照 {_taken_at(pin_snap)} 刷的）", flush=True)
    return pin_company, pin_snap, TEST_COMPANY


def sandbox_snapshot_path() -> Path:
    """沙箱里的规则快照在哪（`_sandbox` 之后调；`run_compare_groups --snapshot-patch` 改的就是它）。"""
    from bll.knowledge import snapshot

    p = snapshot.path()
    if p is None:
        raise SystemExit("沙箱里取不到规则快照的位置")
    return p


#: 这一轮沙箱的几个开关（`_sandbox` 记下；比对组录回放时写进那一盘，回放照着再搭一遍）
SWITCHES: dict = {}
#: 沙箱里一律关掉的几样后台（合同草稿、新手引导、本厂资料取回、画像、向量补算）
_QUIET = (("bll.formats.contract_draft", "AUTO", False), ("bll.onboarding.seen", "AUTO", False),
          ("bll.company", "FETCH_ENABLED", False),
          ("bll.knowledge.profile", "AUTO", False), ("bll.knowledge.vectors", "AUTO_FILL", False),
          ("bll.knowledge.vectors", "BACKGROUND", False))


def formats_for(*, source_first: bool = False, form_model: str = "", second_model: str | None = None,
                twice_on: bool = True, direct_pdf: bool = True, text_model: str | None = None) -> dict:
    """沙箱里那份 formats.yaml：随包模板加这一轮的几个开关（`_sandbox` 的同名参数）。"""
    import io

    import yaml

    tpl = yaml.safe_load(io.open(ROOT / "config" / "formats.example.yaml", encoding="utf-8")) or {}
    tpl.setdefault("prompt", {})["source_first"] = bool(source_first)
    if form_model:
        tpl.setdefault("model", {})["form"] = form_model           # 填表第一遍换哪个模型（对比 kimi / qwen 用）
    if text_model is not None:
        tpl.setdefault("model", {})["text"] = text_model           # 整理成文 / 订货明细 / 图纸第一层那一档换哪个模型
    if second_model is not None:
        tpl.setdefault("twice", {})["second_model"] = second_model
        tpl["twice"]["second_model_fallback"] = ""
    if not twice_on:
        tpl.setdefault("twice", {})["enabled"] = False
    if not direct_pdf:
        tpl.setdefault("pdf", {})["direct"] = False       # 整份扫描 PDF 不直发（kimi 不收 file 段，比的时候给它渲成图那条路）
    return tpl


def set_up_sandbox(sandbox: Path, *, company: Path | None, snapshot: Path | None, llm: dict, formats: dict,
                   patch=setattr) -> None:
    """把一个空目录摆成沙箱的数据盘根：本厂资料与规则快照复制进去、formats.yaml 写进去，数据盘根 / 库 / 模型配置全指到它，
    后台那几样关掉。`_sandbox`（真跑）与比对组的回放（`tools/compare_replay.py`）共用这一份。

    `patch(对象, 名字, 值)`：真跑交 `setattr`（一个进程只搭一个沙箱，不用放回）；测试里的回放交 `monkeypatch.setattr`，
    用例收尾原样放回。"""
    import io
    import shutil

    import yaml

    import bll.ai.llm_client as client
    import bll.config as cfg_mod
    from bll.store import db

    cfg_box = sandbox / "config"
    cfg_box.mkdir(parents=True, exist_ok=True)
    (sandbox / "knowledge").mkdir(exist_ok=True)
    if company is not None:
        shutil.copy2(company, cfg_box / "company.yaml")
    with io.open(cfg_box / "formats.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(formats, f, allow_unicode=True, sort_keys=False)

    patch(cfg_mod, "_data_root", lambda: sandbox)          # 同 main._isolate_db_for_selftest
    patch(cfg_mod, "user_config_dir", lambda: cfg_box)
    patch(db, "default_db_path", lambda: sandbox / "erpf.db")
    patch(db, "load_db_config", lambda: {"engine": "sqlite"})
    # 快照放到沙箱里真正读的那一处（2026-11-15 起按库分开：`knowledge/by_db/<库的短名>/pages.json`）。
    # 放错地方不报错，只是一条公司规则都带不上——11-15 之后头一回真跑时查出来的（2026-11-16）
    if snapshot is not None:
        dst = sandbox_snapshot_path()
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snapshot, dst)
    patch(client, "load_llm_config", lambda: llm)
    for mod, attr, value in _QUIET:
        try:
            m = __import__(mod, fromlist=["x"])
            if hasattr(m, attr):
                patch(m, attr, value)
        except Exception as exc:  # noqa: BLE001 - 关不上就说一声，别让量法起不来
            print(f"{mod}.{attr} 没关上：{exc!r}", file=sys.stderr, flush=True)


def _sandbox(*, source_first: bool, form_model: str = "", second_model: str | None = None,
             twice_on: bool = True, shared_key: bool = False, direct_pdf: bool = True,
             text_model: str | None = None, vision_model: str = "", any_company: bool = False,
             llm_text_model: str = "", materials: tuple[Path, Path, str] | None = None,
             llm_path: str | Path | None = None) -> Path:
    """**真跑但一个字节不写真数据盘**（2026-10-24 `--sandbox`）：data_root 换成临时目录（库、回执、缓存、这份基准都落那里），
    规则快照与本厂资料**复制**进去（没有快照就一条规则都带不上，量出来的什么都不是），模型配置从真数据盘
    读进内存、不落盘；formats.yaml 用随包模板加 `prompt.source_first`（`--source-first` 做 A/B 用）。后台那几样
    （合同草稿、画像、向量补算、本厂资料与工厂能力的取回）一律关掉。回那个沙箱目录。

    本厂资料与规则快照一律是测试那一家的（`TEST_COMPANY`，2026-11-17，`_test_materials`）：这台电脑登录着哪一家都一样；
    `any_company=True`（`--any-company`）才照数据盘上现在这一家的。

    模型配置读 `<data_root>/config/llm.test.yaml`（测试那把 key，`TEST_LLM_NAME`）；没有这份就停下说清，
    `shared_key=True`（`--shared-key`）才读下发给所有公司的 `llm.yaml`——那把 key 是生产在用的，测试的花费不该记在它上面。
    `llm_path`：明给一份模型配置（2026-12-14 用户：比对组「用中融的 api 跑」，同 `run_chat_eval --llm`）；只换 key 与模型那一段，
    本厂资料与规则照旧是测试那一家的，那份文件只读进内存、不落盘。

    `materials=(company.yaml, pages.json, 叫什么)`：本厂资料与规则快照用这两份、不走 `_test_materials`——黄金集用它仿制过的那一套
    （2026-12-14：真的那套里有客户名、员工名、电话、报价，发给 Claude 之前要换掉；qwen 那一边也用同一套，两边才比得了）。"""
    import io

    import yaml

    import bll.config as cfg_mod

    real_root = cfg_mod.data_root()
    test_llm = real_root / "config" / TEST_LLM_NAME
    if llm_path:
        picked = Path(llm_path)
        if not picked.is_file():
            raise SystemExit(f"给的模型配置不在：{picked}")
    elif shared_key:
        picked = real_root / "config" / "llm.yaml"
    elif test_llm.is_file():
        picked = test_llm
    else:
        raise SystemExit(f"真跑测试一律走测试那把 key（{test_llm}），这台机器上没有这份文件；"
                         "照 config/llm.example.yaml 的形状放一份进去，或者明说 --shared-key 用下发的那把。")
    real_llm = yaml.safe_load(io.open(picked, encoding="utf-8")) or {}
    if vision_model and isinstance(real_llm.get("vision"), dict):
        real_llm["vision"]["model"] = vision_model          # 看图那一段换哪个模型（对比用；base_url 与 key 不动）
    if llm_text_model and isinstance(real_llm.get("text"), dict):
        real_llm["text"]["model"] = llm_text_model          # 文本那一段换哪个模型（2026-11-17 qwen3.8-max 对 qwen4-max 用）
    print(f"模型配置：{picked if llm_path else picked.name}" + (f"（看图换成 {vision_model}）" if vision_model else "")
          + (f"（文本换成 {llm_text_model}）" if llm_text_model else ""), flush=True)
    global MATERIALS
    company_src, real_snap, MATERIALS = materials or _test_materials(real_root, any_company=any_company)
    sandbox = Path(tempfile.mkdtemp(prefix="measure-doc-fill-"))
    #: 这一轮沙箱的几个开关（回放时照着再搭一遍，`tools/compare_replay.py`）
    global SWITCHES
    SWITCHES = {"source_first": bool(source_first), "form_model": form_model, "second_model": second_model,
                "twice_on": bool(twice_on), "direct_pdf": bool(direct_pdf), "text_model": text_model}
    set_up_sandbox(sandbox, company=company_src, snapshot=real_snap, llm=real_llm, formats=formats_for(**SWITCHES))
    import bll.ai.llm_client as client

    # 每真发一次请求记一行进沙箱里的回执（2026-11-15，`UsageTape`）
    global TAPE
    if TAPE is not None:
        client.remove_usage_listener(TAPE)
    TAPE = UsageTape(sandbox / CALL_LOG_NAME)
    client.add_usage_listener(TAPE)
    return sandbox


# ---------------------------------------------------------------- 逐条规矩

_DATE_RE = re.compile(r"^\d{4} 年 \d{2}月 \d{2}日$")
_FIXED_WORDING = ("此单价含税", "发货前付清余款", "如需代办运输运费另计")
_SUPPLIER = "锦绣前程玻璃有限责任公司"
_SUPPLIER_TEL = "0317-5281158"
_NUMBERED_RE = re.compile(r"(?m)^\s*(\d+)\s*[、.．]")


def _t(value) -> str:
    """模型回的一格 → 文字（列表按行拼，None 当空串）。"""
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(_t(v) for v in value)
    if isinstance(value, dict):
        return "\n".join(_t(v) for v in value.values())
    return str(value)


@dataclass(frozen=True)
class Rule:
    """一条要查的规矩。`fn(raw, form)` 回 (模型守住了吗, 产物对吗, 说明)；None = 这一份上不适用。"""

    rule: str               # 在规矩文件里是哪一条（「common 二」）
    what: str               # 一句话说清查什么
    cases: tuple            # 只在这几份样本上查；空 = 每份都查
    fn: object


def _dates(raw, form):
    keys = [k for k in ("order_date", "delivery_date") if _t(raw.get(k)).strip()]
    if not keys:
        return None, None, "原文没给日期"
    model_bad = [f"{k}={_t(raw.get(k)).strip()}" for k in keys
                 if not _DATE_RE.match(_t(raw.get(k)).strip())]
    final_bad = [f"{k}={form.data.get(k)}" for k in keys
                 if form.data.get(k) and not _DATE_RE.match(str(form.data.get(k)))]
    return not model_bad, not final_bad, "；".join(model_bad + final_bad)


def _fixed_wording(raw, form):
    """固定话术**由代码贴、由代码去重**，模型写不写都不算违规（2026-09-28 用户拍板删掉 common 七
    「不要自己写」那一条：原件本身就印着那几句时，它和「逐字照抄」打架）。只查产物上别印两遍。"""
    req = _t(raw.get("requirements"))
    wrote = [w for w in _FIXED_WORDING if w in req]
    final = str(form.data.get("requirements") or "")
    twice = [w for w in _FIXED_WORDING if final.count(w) > 1]
    said = ("模型写了：" + "、".join(wrote) + "（不算违规）") if wrote else ""
    if twice:
        said += "；产物上印了两遍：" + "、".join(twice)
    return None, not twice, said


#: 玻璃工艺那几样（规矩「加工要求怎么排」要编号的那一类）
_PROCESS_WORDS = ("磨边", "钢化", "中空", "夹层", "夹胶", "均质", "镀膜", "钻孔", "丝印")


def _numbering(raw, form):
    req = _t(raw.get("requirements"))
    nums = [int(n) for n in _NUMBERED_RE.findall(req)]
    if not nums:
        # 写了玻璃工艺却一条都没编号也算没守住（2026-10-14：原先一律「不适用」，金昌达 4 遍都这样，一次都没数进来）
        if any(w in req for w in _PROCESS_WORDS):
            final_req = str(form.data.get("requirements") or "")
            final_ok = bool(_NUMBERED_RE.findall(final_req)) or not any(w in final_req for w in _PROCESS_WORDS)
            return False, final_ok, "写了玻璃工艺，却一条都没编号"
        return None, None, "加工要求里没有编号条目"
    final_nums = [int(n) for n in _NUMBERED_RE.findall(str(form.data.get("requirements") or ""))]
    ok = nums == list(range(1, len(nums) + 1))
    final_ok = final_nums == list(range(1, len(final_nums) + 1))
    return ok, final_ok, f"编号 {nums}"


def _project_not_in_requirements(raw, form):
    if not _t(raw.get("project_name")).strip():
        return None, None, "没填项目名称"
    bad = "项目名称" in _t(raw.get("requirements"))
    # 产物那一栏由渲染那一步摘重（量法不走渲染），这里只报模型那一栏
    return not bad, None, "加工要求里又写了一遍「项目名称」" if bad else ""


def _supplier_not_customer(raw, form):
    fields = {k: _t(raw.get(k)).strip() for k in ("customer", "customer_tel")}
    bad = [f"{k}={v}" for k, v in fields.items() if v and (_SUPPLIER in v or _SUPPLIER_TEL in v)]
    if _SUPPLIER_TEL in _t(raw.get("requirements")):
        bad.append("加工要求里抄了供方电话")
    final = [f"{k}={form.values.get(k)}" for k in ("customer", "customer_tel")
             if form.values.get(k) and (_SUPPLIER in str(form.values.get(k))
                                        or _SUPPLIER_TEL in str(form.values.get(k)))]
    return not bad, not final, "；".join(bad + final)


def _customer_not_project(raw, form):
    got = _t(raw.get("customer")).strip()
    return "沐鑫" not in got, "沐鑫" not in str(form.values.get("customer") or ""), f"customer={got or '空'}"


def _stamp_full_name(raw, form):
    got = _t(raw.get("customer")).strip()
    if not got:
        return None, None, "章上的需方没认出来（允许：空着让人签前填）"
    return got == "青岛锦绣前程节能玻璃有限公司", \
        str(form.values.get("customer") or "") == "青岛锦绣前程节能玻璃有限公司", f"customer={got}"


def _project_name(raw, form):
    got = _t(raw.get("project_name")).strip()
    return "沐鑫" in got, "沐鑫" in str(form.data.get("project_name") or ""), f"project_name={got or '空'}"


def _config_full_name(raw, form):
    want = "15mm超白钢化+18Ar暖边(结)+15mm超白钢化"
    items = raw.get("items") or []
    got = _t(items[0].get("product_config")).strip() if items and isinstance(items[0], dict) else ""
    fitems = form.data.get("items") or []
    fgot = str(fitems[0].get("product_config") or "") if fitems else ""
    return got == want, fgot == want, f"给的是「{got or '空'}」"


def _workshop_lines_left_out(raw, form):
    req = _t(raw.get("requirements"))
    bad = [w for w in ("切割", "标签", "泰诺风") if w in req]
    final = [w for w in ("切割", "标签", "泰诺风") if w in str(form.data.get("requirements") or "")]
    return not bad, not final, ("印了：" + "、".join(bad)) if bad else ""


def _glass_processes_kept(raw, form):
    req = _t(raw.get("requirements"))
    lost = [w for w in ("磨边", "钢化", "中空") if w not in req]
    flost = [w for w in ("磨边", "钢化", "中空") if w not in str(form.data.get("requirements") or "")]
    return not lost, not flost, ("丢了：" + "、".join(lost)) if lost else ""


def _self_explode_kept(raw, form):
    return "自爆" in _t(raw.get("requirements")), \
        "自爆" in str(form.data.get("requirements") or ""), ""


def _pickup(raw, form):
    got = _t(raw.get("delivery_mode")).strip()
    if not got:
        return None, None, "提货方式没认出来（允许：两个框都空着，签前手勾）"
    wrong = "代办" in got or "送货" in got
    final = str(form.values.get("delivery_mode") or "")
    return not wrong, not ("代办" in final or "送货" in final), f"delivery_mode={got}"


RULES: tuple[Rule, ...] = (
    Rule("common 二", "日期写成「2026 年 09月 18日」", (), _dates),
    Rule("代码接管", "固定话术在产物上不印两遍（模型写不写都行）", (), _fixed_wording),
    Rule("common 四", "编号条目从 1 连号", (), _numbering),
    Rule("common 一", "项目名称不再写进加工要求", (), _project_not_in_requirements),
    Rule("contract 一", "供方（锦绣前程）的名称电话不当成需方", (), _supplier_not_customer),
    Rule("common 一", "需方不是项目名（沐鑫）", ("青岛沐鑫",), _customer_not_project),
    Rule("common 一之二", "红章认出来就写全称", ("青岛沐鑫",), _stamp_full_name),
    Rule("common 一", "标题横杠后面的是项目名称", ("青岛沐鑫",), _project_name),
    Rule("common 三", "玻璃配置写全称（15mm超白钢化…）", ("青岛沐鑫",), _config_full_name),
    Rule("common 四", "切割 / 标签 / 供应商品牌不印", ("青岛沐鑫",), _workshop_lines_left_out),
    Rule("common 四", "磨边 / 钢化 / 中空一条不少", ("青岛沐鑫",), _glass_processes_kept),
    Rule("common 四", "价格付款那一行「此单价含自爆」照抄", ("青岛沐鑫",), _self_explode_kept),
    Rule("common 五", "提货方式只按原文（自提）", ("青岛沐鑫",), _pickup),
)


def check_rules(case: dict, raw: dict, form) -> list[dict]:
    """逐条查。`raw` 是模型原样交回的深拷贝，`form` 是最后要印的那一份。"""
    out = []
    for r in RULES:
        if r.cases and case["name"] not in r.cases:
            continue
        try:
            model_ok, final_ok, said = r.fn(raw or {}, form)
        except Exception as exc:  # noqa: BLE001 - 一条查法写坏了不该毁掉整轮
            model_ok, final_ok, said = None, None, f"这条没查成：{exc!r}"
        out.append({"规矩": r.rule, "查什么": r.what, "模型守住": model_ok,
                    "产物对": final_ok, "说明": said})
    return out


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
    if want == "@today":
        from bll.formats.ai_form import _issue_day

        want = _issue_day()
    if want.startswith("~"):
        try:
            a, b = float(str(got).replace(",", "")), float(want[1:])
        except (TypeError, ValueError):
            return False
        return abs(a - b) <= max(0.01, abs(b) * 0.01)
    return str(got if got is not None else "").strip() == want.strip()


def _fill_capturing(content, layout_key: str, *, verify: bool):
    """跑 `fill_doc_form`，同时截下三样东西：模型原样交回的 JSON（深拷贝，闸门改它之前）、
    提示词字数、闸门的结果。**只在这一次调用期间替换，跑完原样放回。**"""
    from bll.formats import ai_form, form_check, rule_review

    got: dict = {"raw": None, "prompt_chars": 0, "verify": None, "prompt": "",
                 "after_review": None}
    real_ask, real_verify, real_review = ai_form._ask, form_check.verify, rule_review.run

    def ask(prompt, **kw):
        obj, err = real_ask(prompt, **kw)
        if got["raw"] is None:          # 第一次 = 填表那一次（后面复查自己发，不走这里）
            got["prompt_chars"] = len(prompt)
            got["prompt"] = prompt
            got["raw"] = copy.deepcopy(obj) if isinstance(obj, dict) else obj
        return obj, err

    def review(obj, *a, **kw):
        out = real_review(obj, *a, **kw)
        got["after_review"] = copy.deepcopy(out[0]) if isinstance(out[0], dict) else out[0]
        return out

    def check(obj, source_text, **kw):
        if not verify:
            got["verify"] = form_check.VerifyReport(checked=False, why_not="量法里关掉了（对照）")
            return got["verify"]
        got["verify"] = real_verify(obj, source_text, **kw)
        return got["verify"]

    ai_form._ask, form_check.verify, rule_review.run = ask, check, review
    try:
        form = ai_form.fill_doc_form(content, layout_key)
    finally:
        ai_form._ask, form_check.verify, rule_review.run = real_ask, real_verify, real_review
    return form, got


def run_case(case: dict, *, verify: bool) -> dict:
    """跑一份，回一条结果。**不抛**——一份崩了别把整轮毁掉。"""
    from bll.formats.content import read_contents

    paths = [SAMPLES / f for f in case["files"]]
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        return {"样本": case["name"], "跳过": f"samples 里没有：{'、'.join(missing)}"}
    made_dir = Path(tempfile.mkdtemp(prefix="measure_doc_fill_"))
    paths += [_MAKERS[m](made_dir) for m in case.get("make_files") or ()]

    t0 = time.perf_counter()
    try:
        content = read_contents([str(p) for p in paths], notes=case.get("notes"))
        form, got = _fill_capturing(content, case["layout"], verify=verify)
    except Exception as exc:  # noqa: BLE001
        return {"样本": case["name"], "秒": round(time.perf_counter() - t0, 1), "崩了": repr(exc)}
    seconds = round(time.perf_counter() - t0, 1)
    forgetting = _forgetting(case, form, got)

    if not form.ok:
        return {"样本": case["name"], "秒": seconds, "没出来": form.note}

    raw = got["raw"] if isinstance(got["raw"], dict) else {}
    hit, miss = [], []
    for path, want in case["truth"].items():
        if path == "#items":
            got_v = len(form.data.get("items") or [])
        else:
            got_v = _dig(form.data, path)
            if got_v is None:
                got_v = form.values.get(path)
        (hit if _matches(got_v, want) else miss).append(
            {"格": path, "要的": want, "给的": got_v})
    wrongly_filled = [k for k in case["must_be_empty"]
                      if str(form.values.get(k) or form.data.get(k) or "").strip()]
    model_filled = [k for k in case["must_be_empty"] if _t(raw.get(k)).strip()]
    rep = got["verify"]
    return {
        "样本": case["name"],
        "秒": seconds,
        "提示词字数": got["prompt_chars"],
        "对": len(hit),
        "错": len(miss),
        "错在哪": miss,
        "本该空着却填了": wrongly_filled,
        "模型填了本该空着的": model_filled,
        "逐片行数": len(form.data.get("items") or []),
        # 2026-09-28 起能直接读的 Excel 料单由程序读逐片（program），模型那边就交回 0 行
        "逐片行来自": getattr(form, "rows_from", ""),
        "模型交回行数": len(raw.get("items") or []),
        "落地前核对": ({"查了吗": rep.checked, "比了几格": rep.compared, "清了几格": rep.cleared,
                      "没查的原因": rep.why_not} if rep is not None else None),
        "逐条规矩": check_rules(case, raw, form),
        **({"遗忘": forgetting} if forgetting else {}),
        "提示条": [f for f in form.flags][:8],
        "真值出处": case["truth_from"],
        "代码版本": _git_head(),
    }


def _forgetting(case: dict, form, got: dict) -> dict:
    """人这一次交代的东西走到最后还在不在（2026-10-06）。三样：
    ① 临时信息给的格——填表时 / 复查后 / 产物上各对不对（「复查改回原件」= 填表对、复查后不对）；
    ② 填表那一次的提示词里该有的字（照片上抄出来的有没有走到这一步）；
    ③ 该挑上的规则挑上没有（客户名只在临时信息里时）。"""
    out: dict = {}
    want = case.get("notes_truth") or {}
    if want:
        raw = got["raw"] if isinstance(got["raw"], dict) else {}
        after = got["after_review"] if isinstance(got["after_review"], dict) else None
        cells = []
        for key, value in want.items():
            final = form.values.get(key) if key in form.values else form.data.get(key)
            row = {"格": key, "要的": value,
                   "填表时": _matches(_t(raw.get(key)).strip(), value),
                   "复查后": None if after is None else _matches(_t(after.get(key)).strip(), value),
                   "产物": _matches(_t(final).strip(), value)}
            row["复查改回"] = bool(row["填表时"] and row["复查后"] is False)
            cells.append(row)
        out["临时信息格"] = cells
    must = case.get("prompt_must_contain") or []
    if must:
        out["提示词里有"] = {w: (w in got["prompt"]) for w in must}
    rules = case.get("expect_rules") or []
    if rules:
        out["规则挑上了"] = {t: (t in (form.rule_titles or [])) for t in rules}
    return out


def _git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _rule_table(rows: list[dict]) -> list[str]:
    """把每一轮的逐条结果按规矩汇总：跑了几次、模型没守住几次、产物上还错几次。"""
    agg: dict[tuple, dict] = {}
    for row in rows:
        for r in row.get("逐条规矩") or []:
            key = (r["规矩"], r["查什么"])
            a = agg.setdefault(key, {"适用": 0, "模型没守住": 0, "产物错": 0, "不适用": 0, "例": []})
            # 两栏都是 None 才算「不适用」；只查产物的那几条（代码接管的）模型那一栏是 None
            if r["模型守住"] is None and r["产物对"] is None:
                a["不适用"] += 1
                if r["说明"] and r["说明"] not in a["例"]:
                    a["例"].append(r["说明"])
                continue
            a["适用"] += 1
            if r["模型守住"] is False:
                a["模型没守住"] += 1
            if r["产物对"] is False:
                a["产物错"] += 1
            if (r["模型守住"] is False or r["产物对"] is False or r["模型守住"] is None) \
                    and r["说明"] and r["说明"] not in a["例"]:
                a["例"].append(r["说明"])
    lines = ["规矩 | 查什么 | 适用次数 | 模型没守住 | 产物上还错 | 不适用 | 例子"]
    for (rule, what), a in agg.items():
        lines.append(f"{rule} | {what} | {a['适用']} | {a['模型没守住']} | {a['产物错']} | "
                     f"{a['不适用']} | {'；'.join(a['例'][:2])}")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="量一量模型守住了哪几条规矩（真跑，打真模型）")
    ap.add_argument("--case", default="", help="只跑名字里含这几个字的样本")
    ap.add_argument("--repeat", type=int, default=1, help="同一份跑几遍（看稳不稳）")
    ap.add_argument("--no-verify", action="store_true", help="关掉落地前逐格核对再跑（做对照）")
    ap.add_argument("--sandbox", action="store_true",
                    help="data_root 换成临时目录、规则快照与本厂资料复制进去、模型配置只读进内存：真数据盘一个字节不写")
    ap.add_argument("--source-first", action="store_true",
                    help="填表提示词原文在前（formats.yaml 的 prompt.source_first，2026-10-24 A/B 用）；只在 --sandbox 下管用")
    ap.add_argument("--form-model", default="",
                    help="填表第一遍换哪个模型（formats.yaml 的 model.form；对比 kimi 与 qwen 用）；只在 --sandbox 下管用")
    ap.add_argument("--second-model", default=None,
                    help="第二遍用哪个模型（空串 = 两遍同一个模型，备选也清掉）；只在 --sandbox 下管用")
    ap.add_argument("--no-twice", "--once", dest="no_twice", action="store_true",
                    help="关掉跑两遍比一比、只跑一遍（只量第一遍那个模型，花费约三分之一）；只在 --sandbox 下管用")
    ap.add_argument("--shared-key", action="store_true",
                    help="用下发给所有公司的 llm.yaml 那把 key（缺省只认测试那把 llm.test.yaml）；只在 --sandbox 下管用")
    ap.add_argument("--no-direct-pdf", action="store_true",
                    help="整份扫描 PDF 不直发、渲成图走看图那条路（给不收 file 段的模型做对比）；只在 --sandbox 下管用")
    ap.add_argument("--text-model", default=None,
                    help="整理成文 / 订货明细 / 图纸第一层那一档（formats.yaml 的 model.text）换哪个模型；只在 --sandbox 下管用")
    ap.add_argument("--vision-model", default="",
                    help="看图那一段（llm.yaml 的 vision.model）换哪个模型，base_url 与 key 不动；只在 --sandbox 下管用")
    ap.add_argument("--llm-text-model", default="",
                    help="文本那一段（llm.yaml 的 text.model：填表、复查、写法整理、对话都用它）换哪个模型，base_url 与 key 不动；"
                         "只在 --sandbox 下管用")
    ap.add_argument("--llm", default="",
                    help="模型配置 yaml（缺省 <data_root>/config/llm.test.yaml；同 run_compare_groups --llm），只读进内存；"
                         "只在 --sandbox 下管用")
    ap.add_argument("--any-company", action="store_true",
                    help=f"本厂资料与规则照数据盘上现在登录的这一家的（缺省一律按测试那一家 {TEST_COMPANY} 的算）；"
                         "结果不能和以前的直接比、评测闸门不认；只在 --sandbox 下管用")
    args = ap.parse_args()
    if (args.source_first or args.form_model or args.second_model is not None or args.no_twice or args.any_company
            or args.shared_key or args.no_direct_pdf or args.text_model is not None or args.vision_model
            or args.llm_text_model or args.llm) and not args.sandbox:
        print("--source-first / --form-model / --second-model / --no-twice / --shared-key / --no-direct-pdf / --text-model / --vision-model"
              " / --any-company / --llm 只在 --sandbox 下管用（它们改的是沙箱里那份配置）。")
        return 2
    if args.sandbox:
        print(f"沙箱：{_sandbox(source_first=args.source_first, form_model=args.form_model, second_model=args.second_model, twice_on=not args.no_twice, shared_key=args.shared_key, direct_pdf=not args.no_direct_pdf, text_model=args.text_model, vision_model=args.vision_model, any_company=args.any_company, llm_text_model=args.llm_text_model, llm_path=args.llm or None)}", flush=True)
    else:
        # 不进沙箱时用的就是数据盘上现在这一家的（评测闸门只认测试那一家的那几行）
        import bll.config as cfg_mod

        global MATERIALS
        MATERIALS = cfg_mod.logged_in_company() or "单机"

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

    global TAPE
    if TAPE is None:
        # 不在沙箱里也记一卷，只在内存里（不往真数据盘写回执）
        from bll.ai import llm_client as client

        TAPE = UsageTape(None)
        client.add_usage_listener(TAPE)
    start = TAPE.mark()
    rows = []
    for case in cases:
        for i in range(max(1, args.repeat)):
            print(f"跑 {case['name']}" + (f"（第 {i + 1} 遍）" if args.repeat > 1 else "") + " …",
                  flush=True)
            mark = TAPE.mark()
            row = run_case(case, verify=not args.no_verify)
            row["逐格核对"] = "关" if args.no_verify else "开"
            row["跑两遍"] = "关" if args.no_twice else "开"
            row["本厂资料"] = MATERIALS
            row["用量"] = tally(TAPE.since(mark))
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False, indent=1))

    total_hit = sum(r.get("对", 0) for r in rows)
    total = total_hit + sum(r.get("错", 0) for r in rows)
    bad = sum(len(r.get("本该空着却填了") or []) for r in rows)
    print(f"\n合计：真值 {total} 格里对了 {total_hit} 格"
          + (f"；另有 {bad} 格本该空着却填了（那是编数，比填错还糟）" if bad else ""))
    print("\n逐条规矩（「模型没守住」查的是模型原样交回的，「产物上还错」查的是最后要印的）：")
    for line in _rule_table(rows):
        print("  " + line)
    print("\n这一轮调模型花了多少：")
    for line in tally_lines(tally(TAPE.since(start))) or ["一次都没调到模型"]:
        print("  " + line)
    if TAPE.path is not None:
        print(f"  逐次记在 {TAPE.path}")
    lost = [r for r in rows if r.get("遗忘")]
    if lost:
        print("\n上下文遗忘（人这一次交代的走到最后还在不在）：")
        for r in lost:
            f = r["遗忘"]
            bits = []
            for c in f.get("临时信息格") or []:
                bits.append(f"{c['格']} 填表{'对' if c['填表时'] else '错'}"
                            f"/复查{'—' if c['复查后'] is None else ('对' if c['复查后'] else '错')}"
                            f"/产物{'对' if c['产物'] else '错'}" + ("（复查改回）" if c["复查改回"] else ""))
            bits += [f"提示词里{'有' if ok else '没有'} {w}" for w, ok in (f.get("提示词里有") or {}).items()]
            bits += [f"规则「{t}」{'挑上了' if ok else '没挑上'}" for t, ok in (f.get("规则挑上了") or {}).items()]
            print(f"  {r['样本']}：" + "；".join(bits))

    try:
        from bll import clock
        from bll.config import data_root
        from tools import eval_gate

        head = eval_gate.git_head()
        stamped = [{"时间": clock.now_str(), "git_head": head, **row} for row in rows]
        root = data_root()
        if root.is_dir():
            out = root / "转格式基准.jsonl"
            with open(out, "a", encoding="utf-8-sig", newline="\n") as f:
                for row in stamped:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"已追加到 {out}（改完 prompt 再跑一遍就能和这次比）")
        # 发版前的评测闸门读这一份（2026-11-08，`tools/eval_gate.py`）：落在发版目录旁边，--sandbox 时也写——
        # 它是量法的账，不是业务数据，数据盘一个字节照旧不写
        eval_gate.BASELINE.parent.mkdir(parents=True, exist_ok=True)
        with open(eval_gate.BASELINE, "a", encoding="utf-8-sig", newline="\n") as f:
            for row in stamped:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"也追加到 {eval_gate.BASELINE}（发版前的评测闸门读它；这一轮记在提交 {head or '未知'} 上）")
    except Exception as exc:  # noqa: BLE001 - 记不下来不影响这一轮的结论
        print(f"（结果没记下来：{exc!r}）")
    return 0 if total_hit == total and not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
