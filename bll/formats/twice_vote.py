"""合议：跑两遍不一样的那几格，两个模型各自看过对方的答案再定一次（2026-10-24）。

用户：「为什么kimi和千问不是合作关系？两次跑完应该两者需要统一意见。」原先两遍不一样的格一律清空、交给缺漏确认窗问人
（`twice.py` 文件头）；第二遍换 kimi-k3 真跑比对组，多问的格一下多出二十几格，人一路挑下去，挑错一格就是印错一格。

为什么不让一个模型挑一个就完（铁律 1）：模型挑「哪个像对的」，挑出来的是像不像、不是对不对——「肖文」当需方就很像。
所以这里只认**两边一致、而且原文撑得住**的结论：
- 两个模型（就是填两遍的那两个，各在自己那条线上）拿到同一份原文、同样的规则、这几格的候选（两遍各自填的值），
  每一格从候选里挑一个，并逐字抄一小段原文当依据；原文没给、候选都不对就写「定不了」；
  两遍里只有一遍写了值的那一格，候选多一个「空着」（原文没有提供就选它）。
- 程序核依据（铁律 1）：这一段原文里逐字找得到；挑的值落在这一段里——数字格那个数在里面、宽×高两个数都在里面、
  提货方式按原文说的是送货还是自提（同 `form_check` 那两道闸）、日期的月和日在里面、别的格那几个字在里面。
- 两边挑的一样、依据都核得上，才算定了：挑的是值就用它（同 `twice` 里「只有一个在原文里找得到就用」那一格的待遇，
  后面照样过落地前核对）。两边都选「空着」**不算定了**：这一格照旧清空、照旧问人，空白原版上的那一格不摆那个值的下拉
  （两边都说它撑不住，摆着就是引人点它：组3 聊天里的「肖文」）；不在空白原版上的格（提货方式这类）照旧问、照旧摆——
  第一版两边都说空着就不问，电动门「税金运费」三遍都被定成空着、提货方式悄悄丢了（员工写的是代办运输）。
  两边不一致、有一边定不了、依据核不上、哪一边没回来，都照原样交给确认窗问人。

**先写理由再选**（2026-10-24 真跑逼出来的）：第一版只让它挑一个、抄依据，千问与 kimi 在组1 五行宽高上各挑各的——都挑排在第一的那个
（也就是自己原来的答案），千问抄的依据是「玻璃 1620×6810= 7块」、规则写明前一个是高，它照样挑 6810×1620。改成每一格先用一两句写
「规则怎么说、原文怎么写、所以是哪个」再选，两个模型五行全挑成 1620×6810 这一种（与员工那份一致）。理由只给模型自己用，不进回执。
两边谁先谁后会偏向（摆在前面的那个）：候选在第一个模型那里按第一遍、第二遍的先后摆，在第二个模型那里倒过来。
不上屏（2026-10-15 不说 AI 怎么干的活），只进回执（`转格式记录.log`「跑两遍」→「合议」）。
开关与上限在 `formats.yaml` 的 `twice` 段（`vote` / `vote_max_cells`），代码层同缺省。
"""

from __future__ import annotations

import re
import sys
import unicodedata
from dataclasses import dataclass, field

BLANK = "空着"
UNSURE = "定不了"
_UNSURE_WORDS = ("定不了", "不确定", "无法", "都不对", "不能确定")
#: 依据最多认多长（逐字抄的一小段原文；太长等于把整份原文抄回来，核了也白核）
_QUOTE_MAX = 200


@dataclass
class Question:
    qid: str
    cell: object                  # `twice.Cell`
    candidates: list = field(default_factory=list)


@dataclass
class Report:
    ran: bool = False
    why: str = ""
    asked: int = 0
    agreed: list = field(default_factory=list)       # 定了、用了值的格
    blanked: list = field(default_factory=list)      # 两边都说原文没有、空着的格
    split: int = 0                                   # 两边挑的不一样
    unsure: int = 0                                  # 有一边定不了
    unverified: int = 0                              # 有一边的依据核不上
    calls_failed: int = 0
    model_b: str = ""                                # 第二边实际用的模型（空串 = 同第一边）
    model_b_fallback: bool = False                   # 第二个模型没回来、照第一边的模型再问了

    def receipt(self) -> dict:
        return {
            "跑了吗": self.ran,
            "没跑的原因": self.why,
            "合议几格": self.asked,
            "定了的格": list(self.agreed),
            "定成空着的格": list(self.blanked),
            "两边不一致": self.split,
            "有一边定不了": self.unsure,
            "依据核不上": self.unverified,
            "没回来的": self.calls_failed,
            "第二边的模型": self.model_b,
            "第二个模型没回来": self.model_b_fallback,
        }


def questions(res, max_cells: int) -> list[Question]:
    """要合议的格：两遍不一样、又没被「只有一个在原文里」直接定掉的。"""
    out: list[Question] = []
    for cell in res.cells:
        if cell.take is not None or getattr(cell, "agreed_blank", False):
            continue
        cands = [str(c) for c in cell.choices if str(c or "").strip()]
        if not cands:
            continue
        if len(cands) == 1:
            cands.append(BLANK)
        out.append(Question(f"q{len(out) + 1}", cell, cands))
        if len(out) >= max_cells:
            break
    return out


def prompt(qs: list[Question], *, kind_zh: str, source_a: str, source_b: str = "", rules_text: str = "",
           notes: bool = False, reverse: bool = False) -> str:
    """一个模型那一次的提示词。`reverse`：候选倒过来摆（第二个模型那一边，见文件头）。"""
    lines = [
        f"两位填单员读同一份原件、填同一张《{kind_zh or '单据'}》，下面这几格两人填得不一样。"
        "请对着原文和规则，每一格从「候选」里挑出对的那一个。",
        "1. 只能从这一格的候选里挑，原样抄回来；原文里找不到撑得住它的依据、或者候选都不对，写「定不了」。"
        "候选里有「空着」的，表示另一位没填——原文确实没有提供这一项就选「空着」。",
        "2. 「依据」逐字抄原文里撑得住你这个选择的那一小段（不超过 80 个字），一个字都不要改、不要补；"
        "选「空着」或「定不了」时依据写空串。",
        "3. 规则里写了这一格怎么认的（宽和高怎么分、需方是谁、提货方式怎么算），照规则定。",
        "4. 每一格**先在「理由」里用一两句写清**：规则对这一格怎么说、原文是怎么写的、所以该是哪个；"
        "再写「依据」，最后写「选」。",
    ]
    if notes:
        lines.append("5. 标着「临时信息」的那一段是用户手写的更正：它和文件对不上时，以临时信息为准。")
    lines.append('只输出一个 JSON 对象，不要写别的话：{"answers":[{"id":"q1","理由":"…","依据":"…","选":"…"}]}')
    if str(rules_text or "").strip():
        lines += ["", "【这种单据的规则】", str(rules_text).strip()]
    lines += ["", "【原文开始】", str(source_a or "").strip(), "【原文结束】"]
    if str(source_b or "").strip() and str(source_b).strip() != str(source_a or "").strip():
        lines += ["", "【同一份原件，另一次从图上抄的字】", str(source_b).strip(), "【另一次抄的字结束】"]
    lines += ["", "【两人填得不一样的格】"]
    for q in qs:
        cands = list(q.candidates)
        if reverse:
            vals = [c for c in cands if c != BLANK]
            cands = list(reversed(vals)) + [c for c in cands if c == BLANK]
        lines.append(f"{q.qid}｜{q.cell.label}｜候选：" + " / ".join(cands))
    return "\n".join(lines)


def _qkey(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def _nums(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", str(text or "")).replace(",", ""))


def _match(pick, q: Question):
    """模型写回来的「选」对上哪个候选；`UNSURE` / `BLANK` / None（对不上任何一个）。"""
    from bll.formats.twice import _key

    text = str(pick if pick is not None else "").strip()
    if not text:
        return None
    if any(w in text for w in _UNSURE_WORDS):
        return UNSURE
    for cand in q.candidates:
        if text == cand:
            return cand
    if BLANK in q.candidates and text in (BLANK, "空", "不填", "原文没有", "null", "None"):
        return BLANK
    if q.cell.item_field == "size":
        got = _nums(text)
        for cand in q.candidates:
            if cand != BLANK and _nums(cand) == got and len(got) == 2:
                return cand
        return None
    hits = [c for c in q.candidates if c != BLANK and _key(c) == _key(text)]
    if not hits and q.cell.path == "delivery_mode":
        # 「乙方送货」「送货」与候选上写的「代办运输」是一回事（`_delivery_mode` 翻成同一个词）
        from bll.formats.ai_form import _delivery_mode

        mode = _delivery_mode(text)
        hits = [c for c in q.candidates if c != BLANK and mode and _delivery_mode(c) == mode]
    return hits[0] if len(hits) == 1 else None


def verified(q: Question, pick: str, quote: str, sources) -> bool:
    """依据核得上吗（见文件头）。`空着` 不要依据。"""
    from bll.formats.ai_convert import num_in_text
    from bll.formats.twice import _key

    if pick == BLANK:
        return True
    if pick in (None, UNSURE):
        return False
    quote = str(quote or "")
    qk = _qkey(quote)
    if len(qk) < 2 or len(quote) > _QUOTE_MAX or not any(qk in _qkey(s) for s in sources if s):
        return False
    cell = q.cell
    name = cell.item_field if cell.is_item else cell.path
    if name in ("size", "qty", "unit_price", "deposit", "product_config"):
        nums = _nums(pick)
        if name == "size" and len(nums) != 2:
            return False
        return bool(nums) and all(num_in_text(n, quote) for n in nums)
    if name == "delivery_mode":
        from bll.formats.ai_form import _delivery_mode
        from bll.formats.form_check import pickup_said, ships_said

        mode = _delivery_mode(pick)
        if mode == "乙方送货":
            return ships_said(quote)
        if mode == "甲方自提":
            return pickup_said(quote)
        return False
    if name.endswith("_date"):
        nums = [n for n in _nums(pick) if len(n) != 4]
        return bool(nums) and all(num_in_text(n.lstrip("0") or "0", quote) for n in nums)
    key = _key(pick)
    return bool(key) and key in _key(quote)


def _parse(reply) -> dict:
    """{qid: (选, 依据)}；回的不是那个形状就是空的。"""
    answers = reply.get("answers") if isinstance(reply, dict) else None
    out: dict = {}
    for row in answers if isinstance(answers, list) else []:
        if not isinstance(row, dict):
            continue
        qid = str(row.get("id") or "").strip()
        if qid and qid not in out:
            out[qid] = (row.get("选", row.get("pick")), row.get("依据", row.get("quote")))
    return out


def _ask_b(text: str, *, llm_cfg, model: str, model_b, thinking, should_stop, report: Report):
    """第二边：按先后问第二个模型（`model_b` 一个名字或几个名字，同 `twice.second_models`），都没回来
    （不算按了停止）照第一边的模型再问一次。"""
    names = [model_b] if isinstance(model_b, str) else list(model_b or [])
    for name in names:
        name = str(name or "").strip()
        if not name or name == model:
            continue
        got = _ask(text, llm_cfg=llm_cfg, model=name, thinking=thinking, should_stop=should_stop)
        if got is not None or (should_stop is not None and should_stop()):
            report.model_b = name
            return got
        print(f"[twice_vote] 第二边 {name} 没回来", file=sys.stderr, flush=True)
    if any(str(n or "").strip() and str(n).strip() != model for n in names):
        report.model_b_fallback = True
        print("[twice_vote] 第二个模型都没回来，照第一边的模型再问", file=sys.stderr, flush=True)
    return _ask(text, llm_cfg=llm_cfg, model=model, thinking=thinking, should_stop=should_stop)


def _ask(text: str, *, llm_cfg, model: str, thinking, should_stop):
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    try:
        got = chat([{"role": "user", "content": text}], cfg=llm_cfg, json_mode=True, temperature=0.0,
                   model=model, thinking=thinking, should_stop=should_stop)
    except LlmError as exc:
        print(f"[twice_vote] 合议没成: {exc}", file=sys.stderr, flush=True)
        return None
    if got.stopped or got.truncated:
        return None
    obj = extract_json_object(got.content)
    return obj if isinstance(obj, dict) else None


def run(res, *, source_a: str, source_b: str = "", rules_text: str = "", kind_zh: str = "", notes: bool = False,
        llm_cfg: dict | None = None, model: str = "", model_b: str = "", thinking=None, should_stop=None,
        cfg: dict | None = None) -> Report:
    """合议一次，就地改 `res.cells`（定了的写 `take` / `agreed_blank`），回执记在 `res.vote`。
    两个模型并着跑：第二个在 `twice` 打头的线程里（同填第二遍那一条线），用 `model_b`（一个名字，或 `twice.second_models`
    给的几个按先后试；空 = 同 `model`）；都没回来就照 `model` 再问一次那一边。"""
    from bll.formats.twice import settings

    report = Report()
    conf = settings(cfg)
    if conf.get("vote") is False:
        report.why = "合议关着"
        res.vote = report.receipt()
        return report
    try:
        cap = max(1, int(conf.get("vote_max_cells") or 40))
    except (TypeError, ValueError):
        cap = 40
    qs = questions(res, cap)
    if not qs:
        report.why = "没有要合议的格"
        res.vote = report.receipt()
        return report
    if should_stop is not None and should_stop():
        report.why = "按了停止"
        res.vote = report.receipt()
        return report
    report.ran, report.asked = True, len(qs)
    common = dict(kind_zh=kind_zh, source_a=source_a, source_b=source_b, rules_text=rules_text, notes=notes)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="twice_vote") as pool:
        later = pool.submit(_ask_b, prompt(qs, reverse=True, **common), llm_cfg=llm_cfg, model=model,
                            model_b=model_b, thinking=thinking, should_stop=should_stop, report=report)
        reply_a = _ask(prompt(qs, **common), llm_cfg=llm_cfg, model=model, thinking=thinking,
                       should_stop=should_stop)
        try:
            reply_b = later.result()
        except Exception as exc:  # noqa: BLE001 - 一边出错只是这一次没合议成
            print(f"[twice_vote] 第二边出错: {exc!r}", file=sys.stderr, flush=True)
            reply_b = None
    if reply_a is None or reply_b is None:
        report.calls_failed = int(reply_a is None) + int(reply_b is None)
        report.why = "有一边没回来"
        res.vote = report.receipt()
        return report
    got_a, got_b = _parse(reply_a), _parse(reply_b)
    sources = [source_a, source_b]
    for q in qs:
        pa, qa = got_a.get(q.qid, (None, None))
        pb, qb = got_b.get(q.qid, (None, None))
        ma, mb = _match(pa, q), _match(pb, q)
        if UNSURE in (ma, mb) or ma is None or mb is None:
            report.unsure += 1
            continue
        if ma != mb:
            report.split += 1
            continue
        if not (verified(q, ma, qa, sources) and verified(q, mb, qb, sources)):
            report.unverified += 1
            continue
        if ma == BLANK:
            q.cell.agreed_blank = True
            report.blanked.append(q.cell.path)
        else:
            q.cell.take = ma
            report.agreed.append(q.cell.path)
    res.vote = report.receipt()
    return report

