"""RTF（.rtf，老版 Word / WPS「另存为 RTF」出来的那种）解成纯文字（2026-10-25，随 .doc 一起补的老格式）。

RTF 是纯文本：`{\\rtf1\\ansi\\ansicpg936 ...}`，控制词以反斜杠起头、花括号分组；汉字写成 `\\'c4\\'e3`（按文件头
`\\ansicpg` 声明的代码页，中文机器上是 936 = GBK）或 `\\u25968?`（Unicode 码位，后面跟着给老程序看的替代字，
`\\ucN` 说替代字占几个）。这里只做一件事：把字抠出来，**一个字不改**——段落（`\\par`）换行、格子（`\\cell`）
制表符、行（`\\row`）换行；字体表、颜色表、样式表、文档信息、图片、页眉页脚、域代码这些「目的地」整组跳过，
`\\*` 起头的不认识的目的地也跳过（它就是写给不认识的程序跳过用的）。

判档在 `bll/formats/sniff.py`（开头是 `{\\rtf`）；不看后缀——客户把 RTF 叫成 .doc 发过来的也有。
读不出的说人话、不抛；只读、零 Qt、不联网。
"""

from __future__ import annotations

import codecs
import re
from pathlib import Path

#: 整组跳过的目的地（控制词）
_SKIP_GROUPS = frozenset({
    "fonttbl", "colortbl", "stylesheet", "listtable", "listoverridetable", "revtbl", "rsidtbl",
    "info", "userprops", "docvar", "xmlnstbl", "latentstyles", "datastore", "themedata",
    "colorschememapping", "generator", "template", "mmathPr", "wgrffmtfilter", "background",
    "pict", "object", "objdata", "blipuid", "shpinst", "shprslt", "nonshppict", "sp", "sn", "sv",
    "header", "footer", "headerl", "headerr", "headerf", "footerl", "footerr", "footerf",
    "fldinst", "xe", "tc", "pntext", "panose", "falt", "comment", "doccomm", "atnid", "atnauthor",
    "annotation", "footnote", "ftnsep", "ftnsepc", "aftnsep", "aftnsepc", "creatim", "revtim",
    "printim", "buptim", "operator", "company", "title", "subject", "author", "keywords",
    "category", "manager", "htmltag", "mhtmltag", "lchars", "fchars", "protusertbl", "pgptbl",
})
#: 控制词 → 字
_WORD_CHARS = {
    "par": "\n", "line": "\n", "sect": "\n", "page": "\n", "column": "\n", "lbr": "\n",
    "tab": "\t", "cell": "\t", "nestcell": "\t", "row": "\n", "nestrow": "\n",
    "emdash": "\u2014", "endash": "\u2013", "emspace": " ", "enspace": " ", "qmspace": " ",
    "lquote": "\u2018", "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d",
    "bullet": "\u2022", "zwj": "", "zwnj": "", "ltrmark": "", "rtlmark": "",
}
_TOKEN = re.compile(
    r"\\([a-zA-Z]+)(-?\d+)? ?"          # 控制词，可带数字参数，后面一个空格是分隔符
    r"|\\'([0-9a-fA-F]{2})"             # \'hh：按代码页的一个字节
    r"|\\([^a-zA-Z])"                   # 控制符：\{ \} \\ \~ \- \_ \*
    r"|([{}])"                          # 分组
    r"|([^\\{}]+)",                     # 普通字
    re.S,
)


def rtf_to_text(data: bytes) -> tuple[str, list[str]]:
    """RTF 字节 → (纯文字, 说明)。不是 RTF 返回 ("", [原因])。"""
    if not data.lstrip().startswith(b"{\\rtf"):
        return "", ["这份文件的开头不是 RTF 的标记"]
    # RTF 本身是 7 位 ASCII；个别程序把汉字原样（GBK 字节）写进去，按 latin-1 走一遍让每个字节都保得住
    src = data.decode("latin-1")
    cp = "cp1252"
    m = re.search(r"\\ansicpg(\d+)", src[:2048])
    if m:
        cp = _codec("cp" + m.group(1)) or cp
    elif re.search(r"\\fcharset(134|136)\b", src[:65536]):
        cp = "gbk"
    out: list[str] = []
    pending = bytearray()           # 连着的 \'hh 字节，攒够一个汉字再解
    stack: list[tuple[int, bool]] = []     # (ucskip, 这一组要不要跳过)
    ucskip, skip = 1, False
    to_skip = 0                     # \uN 后面要跳过的替代字个数

    def flush() -> None:
        if pending:
            out.append(pending.decode(cp, errors="replace"))
            del pending[:]

    pos = 0
    n = len(src)
    while pos < n:
        m = _TOKEN.match(src, pos)
        if m is None:
            pos += 1
            continue
        pos = m.end()
        word, arg, hexbyte, ctrl, brace, plain = m.groups()
        if brace == "{":
            flush()
            stack.append((ucskip, skip))
            continue
        if brace == "}":
            flush()
            if stack:
                ucskip, skip = stack.pop()
            continue
        if ctrl is not None:
            if ctrl == "*":
                # \*\xxx：不认识的目的地整组跳；认识的（fldinst 之外）照常
                nxt = _TOKEN.match(src, pos)
                if nxt is not None and nxt.group(1) is not None and nxt.group(1) not in ("fldrslt",):
                    skip = True
                continue
            if skip:
                continue
            if to_skip:
                to_skip -= 1
                continue
            flush()
            if ctrl in "{}\\":
                out.append(ctrl)
            elif ctrl == "~":
                out.append(" ")
            elif ctrl == "_":
                out.append("-")
            elif ctrl == "\n" or ctrl == "\r":
                pass                        # 反斜杠加换行 = 段落（老写法），上面 \par 已经够用；这里不重复
            continue
        if hexbyte is not None:
            if skip:
                continue
            if to_skip:
                to_skip -= 1
                continue
            pending.append(int(hexbyte, 16))
            continue
        if word is not None:
            if word in _SKIP_GROUPS:
                skip = True
                continue
            if skip:
                if word == "bin" and arg:
                    pos += max(0, int(arg))   # 二进制数据按长度跳
                continue
            if word == "uc":
                ucskip = int(arg or 1)
                continue
            if word == "u" and arg is not None:
                flush()
                code = int(arg)
                if code < 0:
                    code += 65536
                out.append(chr(code) if 0 < code < 0x110000 else "")
                to_skip = ucskip
                continue
            if word == "bin" and arg:
                pos += max(0, int(arg))
                continue
            if to_skip and word in _WORD_CHARS:
                to_skip = 0                 # 替代字只会是普通字或 \'hh，碰到别的控制词就不跳了
            if word in _WORD_CHARS:
                flush()
                out.append(_WORD_CHARS[word])
            continue
        if plain is not None:
            if skip:
                continue
            text = plain.replace("\r", "").replace("\n", "")
            if not text:
                continue
            if to_skip:
                cut = min(to_skip, len(text))
                to_skip -= cut
                text = text[cut:]
                if not text:
                    continue
            # 原样写进来的高位字节（非标准）：并进 pending 按代码页解
            for ch in text:
                if ord(ch) > 0x7F:
                    pending.append(ord(ch))
                else:
                    flush()
                    out.append(ch)
    flush()
    text = "".join(out)
    lines = [ln.strip() for ln in text.split("\n")]       # 行首行尾的空白（含格子末尾那个制表符）不要
    text = "\n".join(lines).strip("\n")
    return text, []


def _codec(name: str) -> str:
    try:
        return codecs.lookup(name).name
    except LookupError:
        return ""


def read_rtf(path: str | Path) -> tuple[str, list[str]]:
    """读一份 RTF → (纯文字, 说明)。读不出 ("", [原因])，不抛。"""
    try:
        data = Path(str(path)).read_bytes()
    except OSError as exc:
        return "", [f"文件打不开（{exc.strerror or '读取失败'}）"]
    try:
        return rtf_to_text(data)
    except Exception as exc:  # noqa: BLE001 - 坏文件
        import sys

        print(f"[rtf_io] 读不了 {path}: {exc!r}", file=sys.stderr, flush=True)
        return "", ["这份 RTF 的结构坏了，解不出字"]
