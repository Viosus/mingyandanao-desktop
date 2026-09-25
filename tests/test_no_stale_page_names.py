"""旧页名护栏：界面上、模型看得见的字里不许再出现 2026-09-24 改版退休的页名与界面元素。

改版（CLAUDE.md「外壳换成得到大脑那样」「并页」两条）只换**显示出来的名字**，页面 key 一个没动：

- 接单页 → 资源（资源页）；格式页 → 整理（整理页）；对话 / 对话栏 → 明言AI（右半边那一栏）；
- 词典与话术库 / 词典页 → 知识库的页签（话术库 / 归一词典 / AI 规矩）；关于 → 设置里的一组；
- 顶部阶段条（连同它的「更多」菜单）退休 → 侧栏导航项的角标、导航项右键、头像菜单；
- 索引栏退休 → 侧栏「搜索」（Ctrl+K）；订单表不再是唯一的样子 → 资源页里那一行或那张卡片。

名字换了一半最伤人：界面上一句「到接单页检索栏填上合同号」指向一个侧栏上根本找不到的地方，
人照着去找只会以为功能没了（铁律 6「措辞可以不同，指路必须一致」）；发给模型的工具结果里
写着旧名字，模型会原样转述给人。所以这里扫三处，扫到就红：

1. `activity/`、`ui/`、`bll/` 里 Python 的**字符串字面量**（tokenize 扫，**跳过 docstring 与注释**
   ——那里的旧名字是历史留档，按规矩不动）。相邻字面量隐式拼接按一串算（「接单」「页」拆两截也逃不掉），
   f-string 的文字部分照扫、`{…}` 里的表达式当断点；
2. `config/prompt_*.md`：整份都是发给模型的；
3. `config/*.example.yaml` 的**值**（注释里的历史留档不算）：表单提示、眼睛引导文案都是界面文字。

**不在词表里的，是有意的**（写在这里，免得下一个人「补全」它们）：
- 光秃秃的「接单」「格式」：它们是**工作流阶段名**（`bll/workflow/stages.py` 的
  接单 › 格式 › 核对 › 报价 › 交付，AI 的 `skill_propose` 也按它分），用户只改了页名、没改阶段名
  （memory「改名就是改名」）。所以只认「接单页」「格式页」「「格式」页」这种**说的是页面**的写法。
- 「词典与话术库」（不带「页」）：那是 dict 页自己的名字（`PAGE_TITLES["dict"]`、`page_title`），
  P5 的 spec 定了不改；它现在是知识库里的几个页签，说「打开了词典与话术库」仍是真话。
- 「更多」：资源页**自己有**一颗「更多」键（价目表、交付、台账、当前范围、客户资料），
  「资源页「更多」里的…」是对的指路。退休的是阶段条上那个「更多」菜单——它一定跟着「阶段条」出现，
  「阶段条」在词表里就够了。
- 「订单表单」：那是「订单」那张表单，不是订单表，所以「订单表」后面跟「单」的不算。

真要留一处旧名字，写进下面的 `_ALLOW` 并注明为什么；**用不上的放行条目也会红**，免得名单烂掉。
"""

from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 扫哪几个目录的 Python 源码（界面层 + 业务层；bll/ai 的工具结果是模型看得见的字）
_SCAN_DIRS = ("activity", "ui", "bll")

#: 退休的名字 → 认它的正则。键是报错时说的名字，也是 `_ALLOW` 里用的名字。
_RETIRED: dict[str, str] = {
    "接单页": r"接单页",
    "「接单」页": r"「接单」页",
    "回接单 / 去接单": r"[回去]接单",
    "格式页": r"格式页",
    "「格式」页": r"「格式」页",
    "词典页": r"词典页",
    "词典与话术库页": r"词典与话术库页",
    "对话栏": r"对话栏",
    "对话页": r"对话页",
    "「对话」页": r"「对话」页",
    "索引栏": r"索引栏",
    "阶段条": r"阶段条",
    "订单页": r"订单页",
    "订单表": r"订单表(?!单)",          # 「订单表单」是表单，不是订单表
    "关于页": r"关于页",
}
_RETIRED_RE = {name: re.compile(pat) for name, pat in _RETIRED.items()}

#: 有意留下的旧名字：(相对路径, `_RETIRED` 的键) → 为什么。
#: 这两条都是**写进库里的数据**，不是界面文案：旧行里早就存着这几个字，改字面量只会让新旧两种
#: 写法并存，而且「改名就是改名」那条自证要求存储相关的改动是 0 行。界面上看到它们的地方
#: （话术库的「来源」列、更改记录的备注列）显示的是那一行当初是怎么来的——是历史，不是指路。
_ALLOW: dict[tuple[str, str], str] = {
    ("activity/dict_activity.py", "词典页"):
        "话术库手工新增一条时写进 remark_templates.source_ref 的来历标记「词典页手工新增」（库里的数据）",
    ("bll/formats/to_order.py", "格式页"):
        "存为本单料单时写进 change_log.note 的「格式页识别核对后存为料单」（库里的历史记录）",
}


# ------------------------------------------------------------------ 扫描器（纯函数，下面有自测）

_PREFIX_RE = re.compile(r"^[A-Za-z]*('''|\"\"\"|'|\")", re.S)
_FSTR_START = {getattr(tokenize, n) for n in ("FSTRING_START", "TSTRING_START") if hasattr(tokenize, n)}
_FSTR_MIDDLE = {getattr(tokenize, n) for n in ("FSTRING_MIDDLE", "TSTRING_MIDDLE") if hasattr(tokenize, n)}
_FSTR_END = {getattr(tokenize, n) for n in ("FSTRING_END", "TSTRING_END") if hasattr(tokenize, n)}
#: 两截字面量之间可以夹着这些（换行、注释），仍算隐式拼接的同一串
_GLUE = {tokenize.NL, tokenize.COMMENT}


def _body(token_text: str) -> str:
    """STRING token 去掉前缀与引号。3.8 上 f-string 也是一整个 STRING，`{…}` 原样留着，不碍事。"""
    m = _PREFIX_RE.match(token_text)
    if not m:
        return token_text
    quote = m.group(1)
    body = token_text[m.end():]
    return body[:-len(quote)] if body.endswith(quote) else body


def _docstring_spans(tree: ast.AST) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """模块 / 类 / 函数的第一条语句若是字符串常量，就是 docstring——它的起止位置。"""
    spans = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", None) or []
        if not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            v = first.value
            spans.append(((v.lineno, v.col_offset), (v.end_lineno, v.end_col_offset)))
    return spans


def string_literals(src: str) -> list[tuple[int, str]]:
    """源码里每一串字符串字面量（相邻隐式拼接的算一串）：[(起始行号, 文字)]。

    跳过 docstring 与注释；f-string 的 `{…}` 里的东西换成一个断点字符，不与两边拼成词。
    """
    with warnings.catch_warnings():
        # 仓库里有 docstring 写着 `\G` 这类转义，解析时的 SyntaxWarning 与这条护栏无关
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(src)
    spans = _docstring_spans(tree)

    def in_docstring(pos: tuple[int, int]) -> bool:
        return any(a <= pos < b for a, b in spans)

    out: list[tuple[int, str]] = []
    pieces: list[str] = []
    start_line = 0
    depth = 0                      # f-string 嵌套层数

    def flush() -> None:
        nonlocal pieces
        if pieces:
            out.append((start_line, "".join(pieces)))
        pieces = []

    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if depth:
            if tok.type in _FSTR_MIDDLE:
                pieces.append(tok.string)
            elif tok.type in _FSTR_START:
                depth += 1
                pieces.append("\x00")
            elif tok.type in _FSTR_END:
                depth -= 1
            else:
                pieces.append("\x00")      # 替换字段里的表达式：断开，别和两边拼成词
            continue
        if tok.type == tokenize.STRING:
            if in_docstring(tok.start):
                flush()
                continue
            if not pieces:
                start_line = tok.start[0]
            pieces.append(_body(tok.string))
        elif tok.type in _FSTR_START:
            if not pieces:
                start_line = tok.start[0]
            depth = 1
        elif tok.type in _GLUE:
            continue
        else:
            flush()
    flush()
    return out


def stale_names_in(text: str) -> list[str]:
    """这段文字里出现了哪几个退休的名字（`_RETIRED` 的键）。"""
    return [name for name, rx in _RETIRED_RE.items() if rx.search(text)]


def scan_python(src: str) -> list[tuple[int, str, str]]:
    """一份 Python 源码里写着旧名字的字面量：[(行号, 名字, 那一串的前 60 字)]。"""
    hits = []
    for line, text in string_literals(src):
        for name in stale_names_in(text):
            hits.append((line, name, text.replace("\x00", "{…}")[:60]))
    return hits


def _yaml_values(node, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _yaml_values(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _yaml_values(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


# ------------------------------------------------------------------ 扫仓库

def _python_hits() -> list[tuple[str, int, str, str]]:
    hits = []
    for d in _SCAN_DIRS:
        for p in sorted((ROOT / d).rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            rel = p.relative_to(ROOT).as_posix()
            src = p.read_text(encoding="utf-8-sig")
            for line, name, snippet in scan_python(src):
                hits.append((rel, line, name, snippet))
    return hits


def test_no_retired_page_names_in_python_strings() -> None:
    used: set[tuple[str, str]] = set()
    bad = []
    for rel, line, name, snippet in _python_hits():
        if (rel, name) in _ALLOW:
            used.add((rel, name))
            continue
        bad.append(f"{rel}:{line}  「{name}」  {snippet}")
    assert not bad, ("这些字符串里还写着改版退休的名字（界面上或模型看得见），"
                     "换成新名字与今天真实的去处：\n" + "\n".join(bad))
    stale = sorted(set(_ALLOW) - used)
    assert not stale, f"放行名单里这几条已经用不上了，删掉它们：{stale}"


def test_prompts_do_not_name_retired_pages() -> None:
    bad = []
    for p in sorted((ROOT / "config").glob("prompt_*.md")):
        for i, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
            for name in stale_names_in(line):
                bad.append(f"config/{p.name}:{i}  「{name}」  {line.strip()[:60]}")
    assert not bad, "提示词整份都发给模型，里面不许有退休的页名：\n" + "\n".join(bad)


def test_example_yaml_values_do_not_name_retired_pages() -> None:
    """表单提示、眼睛引导文案这些 yaml 的**值**是界面文字；注释里的历史留档不算。"""
    yaml = pytest.importorskip("yaml")
    bad = []
    for p in sorted((ROOT / "config").glob("*.example.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8-sig"))
        for path, value in _yaml_values(data):
            for name in stale_names_in(value):
                bad.append(f"config/{p.name}  {path}  「{name}」  {value.strip()[:60]}")
    assert not bad, "配置模板里这些值还写着退休的名字：\n" + "\n".join(bad)


# ------------------------------------------------------------------ 扫描器自测：真能抓到

_SAMPLE = '''"""模块 docstring：原接单页，这里写旧名字是历史留档。"""

# 注释里写接单页也不算
def f(x):
    """函数 docstring：原格式页。"""
    a = "先到接单页锁定这一单"
    b = ("回资源页出单，"
         "接单"   # 拆成两截、中间夹着注释
         "页那边已经没有了")
    c = f"已打开「格式」页，正在列{x}"
    d = f"去{x}索引栏"
    e = "已打开订单表单"
    g = "intake 接单 / format 格式"
    return a, b, c, d, e, g
'''


def test_scanner_catches_literals_and_skips_docstrings_and_comments() -> None:
    hits = scan_python(_SAMPLE)
    by_line = {(line, name) for line, name, _ in hits}
    assert (6, "接单页") in by_line                                  # 普通字面量
    assert (7, "接单页") in by_line, "隐式拼接拆成两截的也要认出来"
    assert (10, "「格式」页") in by_line                             # f-string 的文字部分
    assert (11, "索引栏") in by_line
    lines = {line for line, _ in by_line}
    assert 1 not in lines and 3 not in lines and 5 not in lines, "docstring 与注释不许算"
    assert 12 not in lines, "「订单表单」是表单，不是订单表"
    assert 13 not in lines, "光秃秃的「接单」「格式」是阶段名，不算页名"


def test_scanner_flags_a_new_offending_literal_in_a_temp_file(tmp_path) -> None:
    """拿一份真文件走一遍（同仓库里扫的那条路），确认新写进去的旧页名会被逮到。"""
    p = tmp_path / "bad.py"
    p.write_text('HINT = "还没锁定合同号：先到接单页检索栏填上合同号"\n', encoding="utf-8")
    hits = scan_python(p.read_text(encoding="utf-8"))
    assert [(line, name) for line, name, _ in hits] == [(1, "接单页")]
    assert stale_names_in("在资源页「更多」里的「当前范围的全部文件」") == []
