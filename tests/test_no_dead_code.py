"""生产代码里不许留「谁都不用」的函数 / 类 / 方法 / 模块级常量（2026-11-15 用户：「现在给整个项目做一个瘦身检查，
删除掉所有多余的代码，合理简化代码的逻辑链。」）。

那一轮按名字扫了一遍全仓，删了三百来个没人用的定义：从 bll 挪走之后 activity / ui 里留下的转引别名、只剩测试在调的
老接口、界面类上只给测试读的方法（挪进 tests/probes_*.py）、只剩测试在拨的分支。这条护栏防它们再长回来，
同时取代了 2026-10-06 那条只管界面类公开方法的 `test_no_test_only_api`（那条按「名字记号数 − 1」判，同名方法
定义了好几份时互相算成了用到，又把文档串里的名字当成字符串——这一轮又挪了四十来个这样的方法）。判据：

- 射程：bll / activity / ui / schemas / web/server / tools / main.py 里的模块级 def、class、类里的方法、模块级赋值。
- 「用到」：这个名字在生产代码里以 Python 词法记号（NAME）出现过——**它的定义那一行、它自己的函数体不算，
  同名的别处定义那一行也不算**（一个名字定义了 5 处、哪儿都没调，5 处都算没人用）；或者在生产代码的**非文档串**
  字符串里整词出现过（getattr、按名字接信号、自检与 Win7 两关的方法名单都写成字符串）；或者在构建脚本里出现过
  （spec / iss / ps1 / bat / sh：打包时按名字调的）。注释、文档串、yaml 注释、前端里的同名单词都不算。
  **测试里用到不算**：只剩测试在调的就是没人用——测试要读的状态写进 tests/probes_*.py（函数名照原方法、第一个参数
  是那个对象），测试钩子写进下面的 `SEAMS` 并写明理由。
- 不查：双下划线名；驼峰名的方法（Qt 覆写）；带路由 / 应用 / fixture 装饰器的函数；继承了框架基类的类的方法
  （HTMLParser、io.TextIOBase…，框架按名字回调）；同一个文件里 `getattr(x, f"前缀{…}")` 按前缀拼出来的名字；
  整份文件在 `WHOLE_FILES` 里的。

真要留一个这样的定义，写进 `SEAMS`（测试钩子）、`CALLBACKS`（框架按名字回调、扫描认不出来的）或 `RESERVED`
（还没接上的预留件，删不删等用户定）并写明理由；这三份名单上的每一条都要还在、而且确实还是没人用
（`test_the_lists_do_not_rot`）。`PENDING_OWNER` 是那一轮在别的会话还没提交的文件里扫出来的，主人收完就删那几行。
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROD_DIRS = ("bll", "activity", "ui", "schemas", "web/server", "tools")
#: 构建脚本：打包时按名字调 Python 函数（ERPF.spec 调 `strip_docstrings.strip_script` 这类）
BUILD_FILES = ("*.spec", "installer/*.iss", "tools/*.ps1", "*.bat", "web/deploy/*.sh", "tools/*.sh", "scripts/*.ps1")

#: 整份不查的文件 → 为什么
WHOLE_FILES = {
    "web/server/testing.py": "网页版测试用的假账号服务 / 假明言大脑，住在生产目录里是有意的（手动联调也用），只有测试在用",
    "bll/quote_core/golden.py": "报价金标准用例的读法，给 tests/test_quote_core*.py 与销售服务端的测试用",
}

_UNBLOCK = "测试钩子：会话级断网之后个别用例要放开这一路（conftest 每条用例收尾再断上）"

#: (文件, 限定名) → 理由。测试钩子：生产代码不调，测试靠它清缓存、断网、换实现。
SEAMS: dict = {
    ("bll/brain/client.py", "unblock_network"): _UNBLOCK,
    ("bll/dwg/oda_install.py", "unblock_network"): _UNBLOCK,
    ("bll/formats/parsex.py", "unblock_network"): _UNBLOCK,
    ("bll/update/client.py", "unblock_network"): _UNBLOCK,
    ("bll/erp_api/session.py", "unblock_network"): _UNBLOCK,
    ("bll/check/ai_review.py", "clear_understand_memo"): "测试钩子：AI 核对的「理解」按内容记着，conftest 每条用例清掉",
    ("bll/rules/trial.py", "forget_baselines"): "测试钩子：试转的基线按内容记着，用例之间清掉",
    ("bll/store/conn_reuse.py", "idle_count"): "测试钩子：用例核对用过的连接确实还回池子了",
    ("ui/widgets/grid_backdrop.py", "reset_config_cache"): "测试钩子：网格底的配置读出来记 2 秒，用例改了配置要清",
    ("web/server/routers/customer_sync.py", "reset_for_tests"): "测试钩子：双端同步清单按人记在进程内，用例之间清掉",
}

#: (文件, 限定名) → 理由。框架按名字回调、或别的扫描认不出的动态取用。
CALLBACKS: dict = {
    **{("bll/dwg/to_pdf.py", f"_Canvas.{n}"): "ezdxf 绘图后端协议：Frontend 按名字回调（鸭子类型，没有基类可认）"
       for n in ("set_background", "exit_entity", "draw_point", "draw_line", "draw_solid_lines", "draw_path",
                 "draw_filled_polygon", "draw_filled_paths", "draw_image")},
}

#: (文件, 限定名) → 理由。还没接上的预留件：删不删由用户定（2026-11-15 瘦身时列给了用户）。
RESERVED: dict = {
    ("bll/inbox/capability.py", "missing_params"): "设备参数问答（2026-09-28「以后在会话窗口里用 AI 引导用户回答」）的那张表，"
                                                   "一直没接上；也是 config/plant.example.yaml 里 raw_glass.brands 唯一的读者。2026-11-15 问卷做成了，"
                                                   "但它问的是 process_review.catalog 那张表（知识库读成的形状，带第几批、怎么问），"
                                                   "这个按 plant.yaml 列没填的旧接口仍只剩测试在用，删不删等用户定",
    # 出单格式一期（2026-12-03，`docs/claude/平台/33-出单格式.md`）分几步提交：这三个第 3～5 步（标记窗、整理页第二个框、
    # 设置页那一组）接上，接上了这几行就该删（「名单烂了没有」那条会逼着删）
    ("bll/formats/company_templates.py", "new_key"): "出单格式一期第 5 步（设置页「新建格式…」）接上",
    ("bll/formats/company_templates.py", "make_params"): "出单格式一期第 3 步（标记窗「保存」）接上",
    ("bll/formats/company_templates.py", "new_formats"): "出单格式一期第 4 步（整理页第二个框列本厂新建的格式）接上",
    ("bll/formats/doc_fields.py", "SUM_ROLES"): "出单格式一期第 3 步（标记窗认按产品汇总那一张表）接上",
    ("bll/formats/doc_fields.py", "field_for_label"): "出单格式一期第 3 步（标记：标签对字段）接上",
    ("bll/formats/doc_fields.py", "role_for_header"): "出单格式一期第 3 步（标记：认表头的列）接上",
    ("bll/formats/doc_fields.py", "catalog_lines"): "出单格式一期第 3 步（标记：认不出的标签交给模型挑）接上",
}

#: (文件, 限定名)。别的会话还没提交的改动里扫出来的（2026-11-15 那一轮没动别人的文件）——主人收完把这几行删掉；
#: 这一份不查「名单烂了没有」，删掉了或用上了都不报。
PENDING_OWNER: set = {
    ("bll/exports_big_contract.py", "LAYOUT_KEY"),
    ("bll/naming.py", "file_in"),
    ("bll/formats/planner.py", "notes_used"),
    ("bll/widgets/format_text.py", "READING"),
    ("bll/widgets/format_text.py", "CONVERTING_DXF"),
    ("bll/widgets/format_text.py", "no_dxf_way"),
    *{("activity/format_activity.py", n) for n in (
        "_TARGETS", "_TEXT_OPTIONS", "_PAGE_MODES", "_TABLE_TARGETS", "_TAKEOFF", "_PDF_SAME", "_NO_MODEL_SAID",
        "_SHEET_SAID", "_RAW_TEXT_SAID", "_TAKEOFF_SAID", "_PDF_SAME_SAID", "_order_no_for_files",
        "FormatActivity._text_options", "FormatActivity._notes_only_blocked", "FormatActivity._on_doc_planned",
        "FormatActivity._clear_export_worker")},
    ("activity/orders_activity.py", "_SOURCE_ZH"),
    ("activity/orders_activity.py", "OrdersActivity._inbox_item"),
}

FRAMEWORK_BASES = {"HTMLParser", "html.parser.HTMLParser", "io.TextIOBase", "TextIOBase", "logging.Handler",
                   "ast.NodeVisitor", "ast.NodeTransformer", "threading.Thread", "logging.Formatter",
                   "json.JSONEncoder", "httpx.BaseTransport", "httpx.SyncByteStream"}
_DECORATOR_SKIP = ("router.", "app.", "fixture", "on_event", "Slot", "overload")
_CAMEL = re.compile(r"^[a-z]+[A-Z]")
_PREFIX = re.compile(r"""getattr\([^,()]+,\s*f?["']([A-Za-z_][A-Za-z0-9_]*)(?:\{|["']\s*\+)""")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _decorators(node) -> list:
    return [ast.unparse(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list]


def unused(sources: dict, build_words: set) -> list:
    """判据本身（纯函数）：`sources` = {相对路径: 源码}，`build_words` = 构建脚本里出现过的词。
    返回 [(相对路径, 限定名, 行号)]：没人用的定义。"""
    defs = []                     # (rel, qual, name, line, end)
    skipped = set()
    uses = defaultdict(list)      # name -> [(rel, line)]
    def_lines = defaultdict(set)  # name -> {(rel, line)}
    strings = set()               # 非文档串字符串里出现过的词
    prefixes = defaultdict(set)
    for rel, src in sources.items():
        tree = ast.parse(src)
        prefixes[rel].update(m.group(1) for m in _PREFIX.finditer(src))
        doc_lines = set()
        for nd in ast.walk(tree):
            if isinstance(nd, ast.Expr) and isinstance(nd.value, ast.Constant) and isinstance(nd.value.value, str):
                doc_lines.update(range(nd.lineno, nd.end_lineno + 1))

        def add(qual, name, node, skip=False):
            defs.append((rel, qual, name, node.lineno, node.end_lineno))
            def_lines[name].add((rel, node.lineno))
            if skip:
                skipped.add((rel, qual))

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                add(node.name, node.name, node, skip=any(k in d for d in _decorators(node) for k in _DECORATOR_SKIP))
                if isinstance(node, ast.ClassDef):
                    framework = bool({ast.unparse(b) for b in node.bases} & FRAMEWORK_BASES)
                    for sub in node.body:
                        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            add(f"{node.name}.{sub.name}", sub.name, sub,
                                skip=framework or bool(_CAMEL.match(sub.name))
                                or any(k in d for d in _decorators(sub) for k in _DECORATOR_SKIP))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    if isinstance(t, ast.Name):
                        add(t.id, t.id, node)
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.NAME:
                uses[tok.string].append((rel, tok.start[0]))
            elif tok.type == tokenize.STRING and tok.start[0] not in doc_lines:
                strings.update(_WORD.findall(tok.string))
    out = []
    for rel, qual, name, line, end in defs:
        if rel in WHOLE_FILES or (rel, qual) in skipped or (name.startswith("__") and name.endswith("__")):
            continue
        if any(name.startswith(pf) for pf in prefixes.get(rel, ())):
            continue
        if name in strings or name in build_words:
            continue
        if any(u not in def_lines[name] and not (u[0] == rel and line <= u[1] <= end) for u in uses[name]):
            continue
        out.append((rel, qual, line))
    return out


def _production() -> tuple[dict, set]:
    sources = {}
    for d in PROD_DIRS:
        for p in (ROOT / d).rglob("*.py"):
            if "__pycache__" not in p.parts:
                sources[p.relative_to(ROOT).as_posix()] = p.read_text(encoding="utf-8")
    sources["main.py"] = (ROOT / "main.py").read_text(encoding="utf-8")
    words = set()
    for pattern in BUILD_FILES:
        for p in ROOT.glob(pattern):
            words.update(_WORD.findall(p.read_text(encoding="utf-8", errors="ignore")))
    return sources, words


def test_production_code_has_no_unused_definitions() -> None:
    listed = {*SEAMS, *CALLBACKS, *RESERVED, *PENDING_OWNER}
    found = [f"{rel}:{line} {qual}" for rel, qual, line in unused(*_production()) if (rel, qual) not in listed]
    assert not found, ("这些定义生产代码一处都不用（只剩测试在调或谁都不调）——删掉；测试要读的状态写进 tests/probes_*.py，"
                       "测试钩子写进 SEAMS、框架回调写进 CALLBACKS 并写明理由：\n" + "\n".join(found))


def test_the_count_sees_through_same_named_definitions() -> None:
    """判据本身：同名的几份定义只算定义、不算互相用到；文档串里写着名字不算；字符串里写着、函数体外调过才算。"""
    src = ('"""模块文档里提到 title_text。"""\n'
           "class A:\n    def title_text(self):\n        return 1\n"
           "class B:\n    def title_text(self):\n        '''又提一次 title_text。'''\n        return 2\n"
           "def by_name(w):\n    return getattr(w, 'sub_text')()\n"
           "class C:\n    def sub_text(self):\n        return 3\n"
           "def called():\n    return 4\n"
           "VALUE = called()\n")
    got = {qual for _, qual, _ in unused({"m.py": src}, set())}
    assert {"A.title_text", "B.title_text"} <= got, got
    assert "C.sub_text" not in got and "called" not in got, got
    assert {"VALUE", "by_name"} <= got, got
    assert "by_name" not in {q for _, q, _ in unused({"m.py": src}, {"by_name"})}, "构建脚本里按名字调的算用到"


def test_the_lists_do_not_rot() -> None:
    """名单上的每一条都还在、而且确实还是没人用——用上了或删掉了就从名单拿掉。"""
    left = {(rel, qual) for rel, qual, _ in unused(*_production())}
    stale = [f"{rel} {qual}" for rel, qual in (*SEAMS, *CALLBACKS, *RESERVED) if (rel, qual) not in left]
    assert not stale, "名单上这几条已经不是「没人用」了（删掉了或用上了），从名单拿掉：\n" + "\n".join(stale)
    for rel in WHOLE_FILES:
        assert (ROOT / rel).is_file(), rel
