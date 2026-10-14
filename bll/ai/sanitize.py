"""模型输出净化：剥 emoji 与 Markdown 记号，落实「UI 纯文字」铁律。

为什么要在代码层做（2026-08-27 真实模型冒烟后加）：
提示词里已明令禁 emoji/禁 Markdown，但真实模型（qwen-plus 实测）仍会输出
「✅ **重点**」这类内容。界面是 PySide6 纯文本气泡，`**粗体**` 不会渲染成粗体，
而是原样显示成星号，反而更难读。提示词管不住的，代码兜住——这是最后一道闸。

口径：
- 只删「格式记号」，不动任何文字内容：数字、单号、中文一个字都不改；
- Markdown 只处理行内强调、标题井号、代码反引号、列表符号这几类**确定是格式**的写法，
  不做完整 Markdown 解析——避免把正文里正常出现的星号/井号误删；
- 表格分隔行（|---|---|）整行删掉，表格内容行把竖线换成中文顿号（保住数据）；
- 流式输出场景按整段处理：分片阶段不净化（会切碎标记），最终 done 文本净化一次。
"""

from __future__ import annotations

import re

# emoji 与常见图形符号（含变体选择符、零宽连接符）
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"   # 各类图形/表情/物件
    "\U0001F1E6-\U0001F1FF"   # 区域指示符（国旗）
    "←-⇿"           # 箭头
    "⌀-⏿"           # 技术符号（⌚⏰等）
    "①-⓿"           # 带圈数字（①②，保留争议但工控界面不用）
    "■-➿"           # 几何图形、杂项符号、装饰符（■●★✅❌⚠等）
    "⬀-⯿"           # 杂项符号箭头
    "️︎"            # 变体选择符
    "‍"                  # 零宽连接符
    "]+",
    flags=re.UNICODE,
)

# 行首标题井号：# ~ ###### 后跟空格
# 井号前的缩进只认**同一行**的空白（`[^\S\n]` = 除换行外的空白）。2026-09-25 复核 C7：原先写成
# `^\s{0,3}`，多行模式下 `^` 落在空行开头、`\s` 把那个空行的换行也吃掉——「正文\n\n## 纪要」
# 剥完成了「正文\n纪要」，各节标题和上一节正文贴在一起、分不出段（明言大脑「复制纪要」实测）。
_HEADING_RE = re.compile(r"^[^\S\n]{0,3}#{1,6}\s+", flags=re.MULTILINE)
# 行首列表符号：- * + 后跟空格（保留缩进层级感，换成中文间隔号）
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+", flags=re.MULTILINE)
# 行内强调：**粗** __粗__ *斜* _斜_（成对才处理，避免误伤乘号/下划线命名）
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__", flags=re.DOTALL)
_ITALIC_RE = re.compile(r"(?<![\w*])\*([^*\n]+?)\*(?![\w*])")
# 代码：```块``` 与 `行内`
# 语言标记（```python）只在它以字母开头、**后面紧跟换行**时才算标记、一并去掉；否则那是正文。
# 2026-09-25 复核 R3#10：原先写成 ```[a-zA-Z0-9_-]*\n? ——单行的 ```370``` 里那个 370
# 被当成语言标记吃掉，正文整段没了，违反上面「数字一个字不改」的承诺。
_FENCE_RE = re.compile(r"```(?:[A-Za-z][A-Za-z0-9_+-]*[ \t]*\n|[ \t]*\n)?(.*?)```",
                       flags=re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+?)`")
# 表格分隔行：|---|:--:|
_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$", flags=re.MULTILINE)
# 水平分割线
_HR_RE = re.compile(r"^\s*([-*_])\s*(?:\1\s*){2,}$", flags=re.MULTILINE)
# 链接 [文字](地址) → 文字（地址）
_LINK_RE = re.compile(r"\[([^\]\n]+)\]\(([^)\n]+)\)")


# 夹在两段字中间的箭头是有意思的（「1001→1011」= 从 1001 改成 1011），换成字，不删。
# 2026-10-14 真 qwen 跑出来的：改 80 格之后它回「D5 1001→1011」，原先整个删掉，屏上成了「10011011」
# ——两个数焊成一个，正是文件头说的「数字一个字不改」的反面。往右的写「到」、双向的写「对」、往左的写「从」；
# 别的箭头（上下、斜的）照删，但删完两边是 ASCII 字母数字就留一个空格，别把两个数焊在一起。
_ARROW_WORDS = (
    (re.compile(r"[ \t]*[→⇒⇨⟶⟹➔➙➛➜➝➞➟➠➡➢➣➤➥➦➧⭢]+[ \t]*"), " 到 "),
    (re.compile(r"[ \t]*[↔⇔⟷⟺⬌⭤]+[ \t]*"), " 对 "),
    (re.compile(r"[ \t]*[←⇐⇦⟵⟸⬅⭠]+[ \t]*"), " 从 "),
)


def _arrows_to_words(text: str) -> str:
    """两边都有字的箭头换成字；行首（当列表符号用的）、行尾的照旧交给 emoji 那一道删。"""
    for pattern, word in _ARROW_WORDS:
        text = pattern.sub(lambda m: word if _between_text(m) else m.group(0), text)
    return text


def _between_text(m: re.Match) -> bool:
    s = m.string
    before = s[:m.start()].rsplit("\n", 1)[-1]
    after = s[m.end():].split("\n", 1)[0]
    return bool(before.strip()) and bool(after.strip())


def _drop_symbol(m: re.Match) -> str:
    s = m.string
    left = s[m.start() - 1] if m.start() else ""
    right = s[m.end()] if m.end() < len(s) else ""
    if left.isascii() and left.isalnum() and right.isascii() and right.isalnum():
        return " "
    return ""


def strip_emoji(text: str) -> str:
    """删 emoji 与图形符号；夹在两段字中间的箭头换成字；顺手清掉因此产生的连续空格。"""
    cleaned = _EMOJI_RE.sub(_drop_symbol, _arrows_to_words(text))
    return re.sub(r"[ \t]{2,}", " ", cleaned)


def strip_markdown(text: str) -> str:
    """剥 Markdown 格式记号，保留全部文字内容。"""
    out = _FENCE_RE.sub(lambda m: m.group(1), text)
    out = _INLINE_CODE_RE.sub(lambda m: m.group(1), out)
    out = _LINK_RE.sub(lambda m: f"{m.group(1)}（{m.group(2)}）", out)
    out = _BOLD_RE.sub(lambda m: m.group(1) or m.group(2) or "", out)
    out = _ITALIC_RE.sub(lambda m: m.group(1), out)
    out = _HEADING_RE.sub("", out)
    out = _HR_RE.sub("", out)
    out = _TABLE_SEP_RE.sub("", out)
    out = _BULLET_RE.sub(lambda m: f"{m.group(1)}· ", out)
    # 表格内容行：竖线换顿号（保数据，去格式）
    lines = []
    for line in out.split("\n"):
        stripped = line.strip()
        if stripped.count("|") >= 2 and stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            line = "　".join(c for c in cells if c)
        lines.append(line)
    return "\n".join(lines)


def sanitize_reply(text: str) -> str:
    """模型回复 → 可直接显示的纯文字（UI 纯文字铁律的最后一道闸）。

    只去格式记号，不改任何文字与数字。空输入原样返回。
    """
    if not text:
        return text
    out = strip_markdown(text)
    out = strip_emoji(out)
    # 收敛连续空行（去掉标题/分割线后容易留下三连空行）
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()
