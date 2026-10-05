"""用例里「换了等于没换」的两种打桩，静态扫一遍（2026-10-04 卡顿与瘦身第五波）。

两种都在全套测试里绿着、却什么都没验：

1. `monkeypatch.setattr(模块, "名字", …, raising=False)` 换了模块里**根本没有**的名字——`raising=False`
   让它静默加一个没人读的属性，被测代码照旧走真的那一份。实见三回：`test_drawings_any` 换
   `service._cache_dir`（真名 `_cache_root`，转换缓存一直落在真数据盘上，第四波修）、
   `test_format_review_fixes` 换 `excel_layouts.load_formats_config`（`_declared` 现取的是 `bll.config`
   那一份，「升级机器读不到那一段」的版式那一半从没验过，本波修）、`test_format_ai_form` 换
   `excel_layouts.find_template`（下一行已经换了真的那一份，这一行多余）。
2. 换 `load_app_config` 让它回一个带 `data_root` 的字典：2026-10-04 起 `<data_root>` 只从
   `bll.config._data_root` 出（CLAUDE.md「data_root 只认一处」），字典里那一格没人读——用例以为换了
   数据盘，其实落在 conftest 给的沙箱里。要换数据盘就换 `bll.config._data_root`。

扫的是源码（AST），不跑那些用例。目标按「这个名字在那一处是怎么来的」认：模块一级或外面那几层函数里
import 进来、这几层函数又没有另行绑定过它（参数、赋值、for / with / except 的目标）的才当模块看；
属性链（`fo.os`）、局部对象一律不判——宁可放过，不误报。

扫出来的每一处按 (文件名, 用例函数名, 换的是什么) 认——不认行号（随手一改就漂），也不整份文件放行
（同一份文件里再写一处同样的错要照样点名）。两份名单：

- `KNOWN`：已经交给那个文件的主人、还没落地的几处。是待办，**只许变短**。
- `INTENTIONAL`：有意这么写的。`raising=False` 不一定是换错了——被测代码本来就用 `getattr(…, 缺省)` /
  `hasattr` 现取的名字（没有才是常态，比如 `bll/dwg/channels.py` 读的 `sys.frozen`），加上它正是那条
  用例要的；反过来钉「字典里那一格没人读」的回归用例，也得故意往 `load_app_config` 里塞一个 `data_root`。
  这份不是待办、不受「只许变短」管，但每一条都要写明是哪一处在读、为什么换上了有效（或者为什么故意让它
  无效）。**不按名字在程序里自动搜 getattr 放行**：同名的东西到处都是，搜到了也证明不了读的就是这一个
  模块，得由写用例的人点名。

两份名单里的每一条都得还逮得到东西：修好了、用例删了，就把那一条一起删掉。

2026-10-04 复核补：原先只有「待办」一份，有意的写法没处记，失败那句话还会对它说「换了等于没换」这句
假话；函数参数（fixture）与外层函数里的绑定没算进去，同名的 fixture 会被当成 import 进来的模块误报；
字符串写法（`setattr("包.模块.名字", 值)`）的值恰好是个字符串时被认成对象写法、静默跳过。
"""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TESTS = ROOT / "tests"

#: 第二种扫法扫出来的那一处「换的是什么」
DATA_ROOT = "data_root"

#: 待办：(文件名, 用例函数名, 换的是什么) → 为什么还在。那个文件的主人修好之后同一笔删掉这一条。
KNOWN = {
    ("test_format_ai_form.py", "test_a_new_blank_needs_no_code_change",
     "bll.formats.excel_layouts.find_template"):
        "2026-10-04 交给 test_format_ai_form 的主人：紧跟着那一行已经换了真的 "
        "`bll.exports_contract.find_template`（excel_layouts 是函数里现 import 它），删掉这一行即可",
    ("test_customers.py", "test_importer_routes_customer_workbook", DATA_ROOT):
        "2026-10-04 交给 test_customers 的主人：那一行与它的 `cfg_mod` import 删掉即可"
        "（数据盘根由 conftest 换）",
}

#: 有意这么写的：(文件名, 用例函数名, 换的是什么) → 是哪一处在读、为什么换上了有效（或者为什么故意
#: 让它无效）。不是待办；现在一条都没有。
INTENTIONAL: dict = {}


def _is_setattr(node) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "setattr")


def _raising_false(call: ast.Call) -> bool:
    for kw in call.keywords:
        if kw.arg == "raising" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
            return True
    return False


def _str_const(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _imports(body) -> dict:
    """这一层（模块或函数）里 import 进来的名字 → 点分路径。只看这一层自己的语句，不往下钻。"""
    out = {}
    for node in body:
        for sub in ast.walk(node) if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                           ast.ClassDef)) else ():
            if isinstance(sub, ast.Import):
                for a in sub.names:
                    if a.asname:
                        out[a.asname] = a.name
                    elif "." not in a.name:
                        out[a.name] = a.name
            elif isinstance(sub, ast.ImportFrom) and sub.module and not sub.level:
                for a in sub.names:
                    out[a.asname or a.name] = f"{sub.module}.{a.name}"
    return out


def _bound(func) -> set:
    """函数里另行绑定过的名字：参数（含 fixture）、赋值、for / with / except 的目标……它们不再是
    import 进来的那个模块。往嵌套函数里钻到的也算上——多认几个只会少判几处，不会误报。"""
    a = func.args
    out = {x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg) if x is not None}
    for sub in ast.walk(func):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
            out.add(sub.id)
        elif isinstance(sub, ast.ExceptHandler) and sub.name:
            out.add(sub.name)
    return out


def _resolve(dotted: str):
    """点分路径 → 对象（模块、或模块里的东西）。导不进来回 None（那就不判，宁可放过不误报）。"""
    try:
        return importlib.import_module(dotted)
    except Exception:  # noqa: BLE001
        pass
    base, _, attr = dotted.rpartition(".")
    if not base:
        return None
    try:
        return getattr(importlib.import_module(base), attr)
    except Exception:  # noqa: BLE001
        return None


def _setattr_calls(tree) -> list:
    """每一处 `…setattr(…)` 与它外面那几层函数（由外到里；模块一级的是空元组）。"""
    out = []

    def visit(node, stack) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, stack + (child,))
                continue
            if _is_setattr(child):
                out.append((child, stack))
            visit(child, stack)

    visit(tree, ())
    return out


def _test_name(stack) -> str:
    """名单里认的「用例函数名」：最外面那一层函数（用例、fixture 或帮手函数；嵌在里面的帮手算在外层
    头上）；模块一级的是空串。"""
    return stack[0].name if stack else ""


def missing_targets(source: str) -> list:
    """`raising=False` 换了目标里没有的名字的那几处：[(行号, 用例函数名, "点分路径.名字")]。"""
    tree = ast.parse(source)
    module_level = _imports(tree.body)
    out = []
    for call, stack in _setattr_calls(tree):
        if not _raising_false(call):
            continue
        args = call.args
        if args and _str_const(args[0]):
            # 字符串写法 `setattr("包.模块.名字", 值)`：值是什么都行（先认这一种，值恰好是个字符串时
            # 别被下面的对象写法认走）
            dotted, _, name = args[0].value.rpartition(".")
        elif len(args) >= 2 and _str_const(args[1]):
            target, name = args[0], args[1].value
            names = dict(module_level)
            rebound: set = set()
            for func in stack:                   # 由外到里：里层的 import 盖住外层的
                names.update(_imports(func.body))
                rebound |= _bound(func)
            if not isinstance(target, ast.Name) or target.id in rebound or target.id not in names:
                continue
            dotted = names[target.id]
        else:
            continue
        obj = _resolve(dotted) if dotted else None
        if obj is not None and not hasattr(obj, name):
            out.append((call.lineno, _test_name(stack), f"{dotted}.{name}"))
    return sorted(out)


def fake_data_root(source: str) -> list:
    """换 `load_app_config` 回一个带 `data_root` 的字典的那几处：[(行号, 用例函数名, "data_root")]。"""
    out = []
    for call, stack in _setattr_calls(ast.parse(source)):
        args = call.args
        if len(args) >= 3 and isinstance(args[1], ast.Constant) and args[1].value == "load_app_config":
            value = args[2]
        elif len(args) >= 2 and _str_const(args[0]) and args[0].value.endswith(".load_app_config"):
            value = args[1]
        else:
            continue
        for sub in ast.walk(value):
            if isinstance(sub, ast.Dict) and any(
                    isinstance(k, ast.Constant) and k.value == DATA_ROOT for k in sub.keys):
                out.append((call.lineno, _test_name(stack), DATA_ROOT))
                break
    return sorted(out)


def unexplained(hits, *, known=None, intentional=None) -> list:
    """扫出来、又没记在两份名单里的那几处（`hits` 的每一条是 (文件名, 行号, 用例函数名, 换的是什么)）。"""
    known = KNOWN if known is None else known
    intentional = INTENTIONAL if intentional is None else intentional
    return [h for h in hits if (h[0], h[2], h[3]) not in known and (h[0], h[2], h[3]) not in intentional]


#: 一次跑里每种扫法只扫一遍（几百份用例逐份 parse，名单那条用例要再用一次）
_SCANNED: dict = {}


def _scan(fn) -> list:
    """全部用例扫一遍：[(文件名, 行号, 用例函数名, 换的是什么)]。"""
    if fn.__name__ not in _SCANNED:
        got = []
        for path in sorted(TESTS.glob("*.py")):
            if path.name == Path(__file__).name:
                continue
            got += [(path.name, *hit) for hit in fn(path.read_text(encoding="utf-8"))]
        _SCANNED[fn.__name__] = got
    return _SCANNED[fn.__name__]


def test_no_raising_false_patch_targets_a_name_that_is_not_there() -> None:
    left = unexplained(_scan(missing_targets))
    assert not left, (
        "这几处 `raising=False` 换的名字目标里没有。名字换错了（被测代码读的是别的名字）就是换了等于没换，"
        "被测代码照旧走真的那一份——换成它真正读的那一个，并去掉 raising=False；被测代码本来就用 "
        "`getattr(…, 缺省)` / `hasattr` 现取这个名字（没有才是常态，比如 `sys.frozen`），就记进本文件的 "
        f"INTENTIONAL，写明是哪一处在读：{left}")


def test_no_test_fakes_data_root_through_load_app_config() -> None:
    left = unexplained(_scan(fake_data_root))
    assert not left, ("`load_app_config` 里的 data_root 2026-10-04 起没人读（只认 `bll.config._data_root`）。"
                      "数据盘根由 conftest 换；要指定位置就换 `bll.config._data_root`。故意塞进去、反过来钉"
                      f"「没人读」的回归用例记进本文件的 INTENTIONAL：{left}")


def test_known_lists_do_not_rot() -> None:
    """两份名单里的每一条都得还逮得到东西：修好了、用例删了，就把那一条一起删掉；有意的那份每条都写明为什么。"""
    found = {(f, test, what) for f, _line, test, what in _scan(missing_targets) + _scan(fake_data_root)}
    assert set(KNOWN) <= found, f"这几条已经修好了，从 KNOWN 删掉：{set(KNOWN) - found}"
    assert set(INTENTIONAL) <= found, f"这几条的用例已经不这么写了，从 INTENTIONAL 删掉：{set(INTENTIONAL) - found}"
    assert not set(KNOWN) & set(INTENTIONAL), "同一处不能既是待办又是有意的"
    assert all(str(why).strip() for why in INTENTIONAL.values()), "有意的每一条都得写明是哪一处在读、为什么"


def test_the_scanners_catch_planted_mistakes() -> None:
    """护栏自己得会响：换错名字的、换 data_root 的都要点名；换对了的、换在局部对象 / fixture 参数上的不点名；
    有意的那份按 (文件, 用例, 换的是什么) 放行，同一条用例里换错的别的名字照样点名。"""
    bad = (
        "from bll.formats import excel_layouts\n"
        "import bll.config as cfg_mod\n"
        "import sys\n"
        "def test_x(monkeypatch):\n"
        "    monkeypatch.setattr(excel_layouts, 'zz_no_such_name', 1, raising=False)\n"
        "    monkeypatch.setattr(excel_layouts, '_declared', lambda: [], raising=False)\n"
        "    monkeypatch.setattr('bll.config.zz_also_missing', 'a string value', raising=False)\n"
        "    monkeypatch.setattr(cfg_mod, 'load_app_config', lambda: {'data_root': 'x'})\n"
        "    monkeypatch.setattr('bll.config.load_app_config', lambda: {'order_no': {}})\n"
        "def test_y(monkeypatch):\n"
        "    excel_layouts = object()\n"
        "    monkeypatch.setattr(excel_layouts, 'zz_on_a_local_object', 1, raising=False)\n"
        "def test_z(monkeypatch, cfg_mod):\n"
        "    monkeypatch.setattr(cfg_mod, 'zz_on_a_fixture', 1, raising=False)\n"
        "    def helper():\n"
        "        monkeypatch.setattr(cfg_mod, 'zz_on_the_outer_fixture', 1, raising=False)\n"
        "    helper()\n"
        "def test_frozen(monkeypatch):\n"
        "    monkeypatch.setattr(sys, 'frozen', True, raising=False)\n"
        "    monkeypatch.setattr(sys, 'zz_typo', True, raising=False)\n"
    )
    flagged = missing_targets(bad)
    assert flagged == [(5, "test_x", "bll.formats.excel_layouts.zz_no_such_name"),
                       (7, "test_x", "bll.config.zz_also_missing"),
                       (19, "test_frozen", "sys.frozen"),
                       (20, "test_frozen", "sys.zz_typo")], flagged
    assert fake_data_root(bad) == [(8, "test_x", DATA_ROOT)]

    hits = [("t.py", *h) for h in flagged]
    on_purpose = {("t.py", "test_frozen", "sys.frozen"): "被测代码用 getattr(sys, 'frozen', False) 现取"}
    assert unexplained(hits, known={}, intentional=on_purpose) == [
        ("t.py", 5, "test_x", "bll.formats.excel_layouts.zz_no_such_name"),
        ("t.py", 7, "test_x", "bll.config.zz_also_missing"),
        ("t.py", 20, "test_frozen", "sys.zz_typo"),
    ], "有意的那一条放行，同一条用例里换错的那个照样点名"
    assert unexplained([("t.py", 8, "test_x", DATA_ROOT), ("t.py", 30, "test_w", DATA_ROOT)],
                       known={("t.py", "test_x", DATA_ROOT): "待办"}, intentional={}) == [
        ("t.py", 30, "test_w", DATA_ROOT)], "名单按用例认，同一份文件里新添的一处照样点名"
