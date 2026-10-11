"""参考资料怎么切段（2026-10-10）：按条款 / 按段落 / 按意思，三种切法只此一处；段的大小按 token 估。

用户原话：「chunking 的话我预想的是 1000 token 左右的默认大小，现在看下来有点超了。国标用条款切问题不大，
但是以后有很多零碎的文档一个文档就写一个主题，可能语义去切会更好，要做好准备。」

- **大小按 token 估，不按字数**（`approx_tokens`）：汉字一字算一个 token，英文与数字每 4 个字符算一个，
  标点一个。Qwen 系分词器在中文上约 0.7 个 token 一个汉字，这里按 1 算是**故意估多**——估到 1000 的一段
  真实约 700～900 token，不会超出用户要的「1000 左右」；估少了一段超过模型服务 8192 的上限，整批被拒。
  不带本地分词器（不引依赖，Win7 那套 Python 3.8 也装不上新版 tokenizers）。
- **条款**（`split_by_headings`）：正文里 `### ` 标题行分条（`doc_import` 写的），一条超过上限再按句切
  （句末 。；！？与换行），下一截开头重复上一截的最后一句（重叠一句，别把一句话切成两半）；整条没有
  句读的才按字数硬切、重叠一成。切出来的每一截都带着这一条的标题，单看一截也知道是哪一条。
- **段落**（`split_paragraphs`）：没有标题行的页按空行分段（通篇没有空行的按行），攒到上限一段。
- **按意思**（`semantic_groups` + `semantic_markup`）：相邻、说同一件事的段落并成一段——下一段与当前这一组
  的向量余弦相似度低于门槛就断开，并进去会超上限也断开。结果写回正文成 `### 第 N 段：首句` 标题行，
  之后检索照条款那一套切，**检索那一侧不用知道是怎么切的**。向量由调用方给（`vectors.embed_texts`），
  这里零网络；同一份向量两次切出同一个结果（铁律 1）。门槛至今没在真文档上校过（`config.DEFAULTS` 的
  `import.semantic_threshold`），所以缺省策略仍是 auto（有标题按标题、没有按段落），要按意思切得在
  `knowledge.yaml` 里明写 `import.strategy: semantic`。
"""

from __future__ import annotations

import re

#: 汉字（与 `retrieve._TOKEN_RE` 同一段区间）
_CJK_RE = re.compile(r"[一-鿿]")
_ASCII_RUN_RE = re.compile(r"[A-Za-z0-9]+")
_OTHER_RE = re.compile(r"[^\sA-Za-z0-9一-鿿]")
#: 一句：到句末标点（含紧跟的空白）或换行为止；最后没有句读的尾巴也是一句。全部拼回去逐字等于原文
_SENT_RE = re.compile(r"[^。；！？!?;\n]*(?:[。；！？!?;]+\s*|\n+)|[^。；！？!?;\n]+$")
#: 条款标题行（与 `retrieve.HEADING_RE` 同一条）
HEADING_RE = re.compile(r"^###\s+(.+?)\s*$")

DEFAULT_MAX_TOKENS = 1000


def approx_tokens(text: str) -> int:
    """估这段字约几个 token（故意估多，见文件头）。"""
    text = str(text or "")
    cjk = len(_CJK_RE.findall(text))
    runs = sum((len(r) + 3) // 4 for r in _ASCII_RUN_RE.findall(text))
    other = len(_OTHER_RE.findall(text))
    return cjk + runs + other


def sentences(text: str) -> list[str]:
    """按句切，拼回去逐字等于原文。"""
    return [m.group(0) for m in _SENT_RE.finditer(str(text or "")) if m.group(0)]


def _hard_slices(text: str, max_tokens: int) -> list[str]:
    """没有句读的长串：按字数硬切、重叠一成。"""
    step = max(50, int(max_tokens))
    if len(text) <= step:
        return [text]
    stride = max(1, step - step // 10)
    return [text[i:i + step] for i in range(0, len(text), stride) if text[i:i + step].strip()]


def resplit(text: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> list[str]:
    """一段超过上限就按句再切；下一截开头重复上一截的最后一句。不超上限原样返回一截。"""
    text = str(text or "")
    limit = max(1, int(max_tokens))
    if approx_tokens(text) <= limit:
        return [text]
    pieces: list[str] = []
    cur: list[str] = []
    cur_tok = 0

    def flush() -> None:
        if cur:
            pieces.append("".join(cur).strip())

    for sent in sentences(text):
        tok = approx_tokens(sent)
        if tok > limit:
            flush()
            cur, cur_tok = [], 0
            pieces.extend(_hard_slices(sent.strip(), limit))
            continue
        if cur and cur_tok + tok > limit:
            flush()
            last = cur[-1]
            # 重叠一句：上一截的最后一句放到下一截开头（太长的那一句不重复，省得一截里一半是重叠）
            if approx_tokens(last) <= limit // 4:
                cur, cur_tok = [last], approx_tokens(last)
            else:
                cur, cur_tok = [], 0
        cur.append(sent)
        cur_tok += tok
    flush()
    return [p for p in pieces if p]


def split_by_headings(body: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> list[tuple[str, str]]:
    """有 `### ` 标题行的页：按标题切成 (标题, 正文)，一条太长再按句切（每一截都带标题）。"""
    out: list[tuple[str, str]] = []
    head = ""
    cur: list[str] = []

    def flush() -> None:
        text = "\n".join(cur).strip()
        if text:
            for piece in resplit(text, max_tokens):
                out.append((head, piece))

    for line in str(body or "").replace("\r\n", "\n").split("\n"):
        got = HEADING_RE.match(line)
        if got:
            flush()
            head, cur = got.group(1), []
        else:
            cur.append(line)
    flush()
    return out


def paragraphs(body: str) -> list[str]:
    """段落：有空行按空行分；通篇没有空行（Word 导入的一行一块）就一行一段。"""
    text = str(body or "").replace("\r\n", "\n")
    lines = text.split("\n")
    if any(not ln.strip() for ln in lines) and any(ln.strip() for ln in lines):
        out: list[str] = []
        block: list[str] = []
        for ln in lines + [""]:
            if ln.strip():
                block.append(ln)
            elif block:
                out.append("\n".join(block))
                block = []
        return out
    return [ln for ln in lines if ln.strip()]


def split_paragraphs(body: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> list[tuple[str, str]]:
    """没有标题行的页：按段落攒到上限一段。一段自己就超上限的按句再切。"""
    out: list[tuple[str, str]] = []
    cur: list[str] = []
    size = 0
    limit = max(1, int(max_tokens))

    def flush() -> None:
        text = "\n".join(cur).strip()
        if text:
            for piece in resplit(text, limit):
                out.append(("", piece))

    for block in paragraphs(body):
        tok = approx_tokens(block)
        if cur and size + tok > limit:
            flush()
            cur, size = [], 0
        cur.append(block)
        size += tok
    flush()
    return out


def has_headings(body: str) -> bool:
    return any(HEADING_RE.match(ln) for ln in str(body or "").replace("\r\n", "\n").split("\n"))


def split_page(body: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> list[tuple[str, str]]:
    """一页切成几段 (标题, 正文)：有 `### ` 标题行的按标题切，没有的按段落攒。"""
    if has_headings(body):
        return split_by_headings(body, max_tokens)
    return split_paragraphs(body, max_tokens)


# ---------------------------------------------------------------- 按意思并段

def _unit(vec) -> list[float]:
    vals = [float(x) for x in vec]
    norm = sum(v * v for v in vals) ** 0.5
    return [v / norm for v in vals] if norm > 0 else vals


def semantic_groups(unit_tokens: list[int], vectors: list, *, max_tokens: int = DEFAULT_MAX_TOKENS,
                    threshold: float = 0.6) -> list[list[int]]:
    """相邻段落按意思并组。`unit_tokens[i]` 是第 i 段的 token 估数，`vectors[i]` 是它的向量（任意长度，这里会单位化）。

    判据只有两条：下一段与当前这一组（组内向量的平均）的余弦相似度 < threshold 就断开；并进去超过 max_tokens 也断开。
    返回每一组的段号，顺序不变、一段不丢、不重叠。"""
    n = min(len(unit_tokens), len(vectors))
    if n == 0:
        return []
    vecs = [_unit(v) for v in vectors[:n]]
    limit = max(1, int(max_tokens))
    groups: list[list[int]] = []
    cur = [0]
    tok = int(unit_tokens[0])
    centre = list(vecs[0])
    for i in range(1, n):
        sim = sum(a * b for a, b in zip(_unit(centre), vecs[i]))
        if sim < float(threshold) or tok + int(unit_tokens[i]) > limit:
            groups.append(cur)
            cur, tok, centre = [i], int(unit_tokens[i]), list(vecs[i])
            continue
        cur.append(i)
        tok += int(unit_tokens[i])
        centre = [a + b for a, b in zip(centre, vecs[i])]
    groups.append(cur)
    return groups


def _lead(text: str, limit: int = 24) -> str:
    """一段的首句（最多 limit 个字），当标题用。"""
    first = sentences(text.strip())
    head = (first[0] if first else text).strip().rstrip("。；！？!?;")
    return head if len(head) <= limit else head[:limit] + "…"


def semantic_markup(units: list[str], groups: list[list[int]]) -> str:
    """把并好的组写回正文：每组前面一行 `### 第 N 段：首句`，段落原文一字不改。"""
    lines: list[str] = []
    for n, group in enumerate(groups, start=1):
        if not group:
            continue
        lines.append(f"### 第 {n} 段：{_lead(units[group[0]])}")
        lines.extend(units[i] for i in group)
    return "\n".join(lines)
