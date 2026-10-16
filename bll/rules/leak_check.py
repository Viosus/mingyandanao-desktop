"""草稿规则里有没有带进样本单据上的具体内容（2026-10-16「规则学习」第 ④ 件）。

由来：照 ALA 那一单改规则 9 时，我把员工合同上那几行原话当成示例写进了规则（「项目名称：ALA」「膜系QDE11-58(T)…」
「信义原片；精磨四边。」）。ALA 自己重转出来和员工那份逐行一样，可拿青岛沐鑫那一单回归时，模型写出了原件没有的
「信义原片」——沐鑫原件写的是「同厂家原片」。示例前面加一句「内容换成这一单自己的」挡不住。

判据（确定性，铁律 1；**只提醒不拦**，模型照着改、人在确认卡上看）：把草稿按标点切成小段，一段（或一段里最长的那一截）
**在样本单据里出现过、而现有的规则、空白模板、本厂资料里都没有**，就点出来。现有规则里本来就有的写法（「精磨四边」「打客户自带标」）
不点；本厂自己的名字、地址、账号不点（本厂的规则本来就可以写本厂的事）。点出来的多半是这一单的项目名、膜系号、原片品牌、
某一片的编号尺寸——写进规则就会被抄到别的单上。也会点到「原件写 X 时写成 Y」那种对照里的 X、Y：那种只在原件真有 X 时
才用得上，留不留由模型和人定（交回的说明里写着）。

样本的字只用程序读得出来的（Excel、带文字层的 PDF、Word）：扫描件没有电子文字，查不了，照实说。纯 bll、零 Qt、不调模型。
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

#: 切段用的标点（「-」「=」「.」「#」不切：膜系号、编号、尺寸靠它们连成一个）
_SPLIT = re.compile(r"[\s，,。；;：:、/／|｜（）()\[\]【】{}〈〉《》「」『』“”\"'‘’!！?？…~～—+＋*×]+")
#: 一段不在样本里时，段里找最长的、样本里有而已知里没有的那一截：那一截至少几个字、那一段至少几个字才去找
#: （短了全是「镀膜在」「外视第」这种碎片，2026-10-16 拿规则 9 几版实测）
_INNER_MIN = 4
_INNER_FROM = 6


def _fold(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def texts_of(paths: list) -> tuple[list[str], list[str]]:
    """几份样本文件 → (程序读得出的字, 读不出的那几句)。只用代码抽，不叫模型。"""
    from bll.formats.content import read_content

    texts: list[str] = []
    notes: list[str] = []
    for p in paths or []:
        try:
            content = read_content(str(p))
        except Exception:  # noqa: BLE001 - 一份读不出就跳过它，说一句
            notes.append(f"「{Path(str(p)).name}」读不出来，没拿它查。")
            continue
        bits = [content.text or ""]
        for _name, rows in getattr(content, "grids", None) or []:
            bits.extend(" ".join(str(c) for c in row if c not in (None, "")) for row in rows)
        text = "\n".join(b for b in bits if b)
        if text.strip():
            texts.append(text)
        else:
            notes.append(f"「{Path(str(p)).name}」没有电子文字（扫描件或图片），没拿它查。")
    return texts, notes


def known_texts(rule_pages=(), layouts=("contract", "contract_flat", "order", "statement", "detail"),
                exclude_ids=()) -> list[str]:
    """不算「样本里的具体内容」的那些字：现有规则（随程序发的与库里的）、空白模板、本厂资料。
    `exclude_ids`：正在被改写的那几条（随程序发的、本机文件里的那几条也照它去掉）。"""
    out = [f"{getattr(p, 'title', '')}\n{getattr(p, 'body', '')}" for p in rule_pages or ()]
    skip = set(exclude_ids or ())
    try:
        from bll.knowledge.model import is_rule
        from bll.knowledge.sources import load_shipped

        files, _problems = load_shipped()
        out += [f"{p.title}\n{p.body}" for p in files if is_rule(p) and p.id not in skip]
    except Exception:  # noqa: BLE001 - 取不到就少一份已知，只会多点几段
        pass
    try:
        from bll.formats.excel_layouts import load_layout, template_picture

        for key in layouts:
            layout = load_layout(key)
            if layout.ok:
                out.append(template_picture(layout))
    except Exception:  # noqa: BLE001
        pass
    try:
        from bll import company

        prof = company.profile()
        out += [str(v) for v in prof.values() if isinstance(v, (str, int, float))]
    except Exception:  # noqa: BLE001
        pass
    try:
        from bll.rules import assistant

        out += [f"{k}\n{v}" for k, v in assistant.PROGRAM_FACTS.items()]
    except Exception:  # noqa: BLE001
        pass
    return out


def _worth(text: str, min_chars: int) -> bool:
    """够不够格当一段「具体内容」：两个汉字以上，或者三个字母数字以上（「EN」「OC」这种两个字母的不算）；纯数字不算。"""
    if re.fullmatch(r"[\d.]+", text):
        return False
    cjk = len(re.findall(r"[一-鿿]", text))
    if cjk >= max(2, min_chars):
        return True
    return len(re.findall(r"[A-Za-z0-9]", text)) >= 3


def specific_bits(draft: str, samples: list[str], known: list[str], *, min_chars: int = 2, cap: int = 12) -> list[str]:
    """草稿里在样本里出现过、而已知里都没有的那几段（见文件头）。按草稿里的先后，互相包含的只留长的，最多 `cap` 段。"""
    sample = "\n".join(_fold(s) for s in samples or [] if s)
    if not sample:
        return []
    known_all = "\n".join(_fold(k) for k in known or [] if k)
    found: list[str] = []
    for piece in _SPLIT.split(str(draft or "")):
        folded = _fold(piece)
        if not _worth(folded, min_chars):
            continue
        hit = ""
        if folded in sample:
            if folded not in known_all:
                hit = folded
        elif len(folded) >= _INNER_FROM:
            # 这一段整段不在样本里：找它里面最长的、样本里有而已知里没有的那一截（「例如信义原片」→「信义原片」）
            for size in range(len(folded) - 1, _INNER_MIN - 1, -1):
                for start in range(0, len(folded) - size + 1):
                    sub = folded[start:start + size]
                    if _worth(sub, min_chars) and sub in sample and sub not in known_all:
                        hit = sub
                        break
                if hit:
                    break
        if not hit or any(hit in x for x in found):
            continue
        found = [x for x in found if x not in hit] + [hit]
    return found[:cap]


SAID = ("这几段是样本单据上的原话，现有规则、模板、本厂资料里都没有。写进规则，模型可能把它抄到别的单上"
        "（试过：示例里某一单的原片品牌，被抄到了原件写着「同厂家原片」的另一单上）："
        "示例改用「〈原片品牌〉」这种空位；要留的只能是本厂固定的写法，或者「原件写 X 时写成 Y」那种只在原件真有 X 时才用得上的对照。")


def _conf(cfg: dict | None) -> tuple[int, int]:
    from bll.knowledge.config import settings

    conf = settings(cfg).get("rule_learn") or {}
    try:
        min_chars = max(2, int(conf.get("leak_min_chars") or 2))
    except (TypeError, ValueError):
        min_chars = 2
    try:
        cap = max(1, int(conf.get("leak_cap") or 12))
    except (TypeError, ValueError):
        cap = 12
    return min_chars, cap


def check_drafts(drafts: list[tuple[str, str]], sample_paths, *, exclude_ids=(), cfg: dict | None = None) -> tuple[dict, list[str]]:
    """几份草稿（(叫什么, 标题 + 正文)）对几份样本文件。回 ({叫什么: [几段原话]}, 样本里读不出的那几句)。

    已知的那一份 = 现在生效的规则（本机快照 + 随程序发的，同转格式读的那一份）去掉 `exclude_ids`（正在被改写的那几条：
    它们原来的正文里要是就带着样本原话，改写时更该点出来）、空白模板、本厂资料。"""
    texts, notes = texts_of(sample_paths)
    if not texts:
        return {}, notes
    try:
        from bll.knowledge.model import is_rule
        from bll.knowledge.sources import load_pages

        pages, _status = load_pages(None)
        skip = set(exclude_ids or ())
        rules = [p for p in pages if is_rule(p) and p.id not in skip
                 and not (p.db_id is not None and f"rule:{p.db_id}" in skip)]
    except Exception:  # noqa: BLE001 - 取不到现有规则就少一份已知，只会多点几段
        rules = []
    known = known_texts(rules, exclude_ids=exclude_ids)
    min_chars, cap = _conf(cfg)
    found: dict = {}
    for label, text in drafts or []:
        bits = specific_bits(text, texts, known, min_chars=min_chars, cap=cap)
        if bits:
            found[label] = bits
    return found, notes
