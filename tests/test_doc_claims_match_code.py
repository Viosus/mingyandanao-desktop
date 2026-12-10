"""文件头 / CLAUDE.md 里那几句「代码是什么样」的说法，要和代码对得上（2026-09-25 改版 P9 收尾）。

定位：P9 的文档审计在代码里查出一批过时的说法——注释说「深色底色一格没动」而 DARK 表里外壳
换了色、说「按归档副本重解析」而取件早就改走云端、说「写入口只有一处」而 AI 工具也在写、
CLAUDE.md 说「QMessageBox 还剩五处」而代码里只剩两处。这几句没有一处会报错，只会让下一个
照着注释改代码的人走错路（本仓反复记的「措辞不同，指路必须一致」那一族）。

口径：每条用例**同时看文字与代码**——代码是什么样由用例现场量（DARK 表、源码里的 SQL、
`QMessageBox(` 的调用点），再要求那句话照实写。所以谁改了代码而没改那句话，这里当场变红，
失败信息会写清「说的是什么、实际是什么」。只读文件，不连库、不起 Qt。
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 生产代码的几个根（测试不算：测试里的 SQL 与字符串是造数据用的）
_PROD_DIRS = ("activity", "bll", "ui", "tools")


def _prod_sources():
    for d in _PROD_DIRS:
        for p in sorted((ROOT / d).rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            yield p, p.read_text(encoding="utf-8")
    main = ROOT / "main.py"
    yield main, main.read_text(encoding="utf-8")


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _module_doc(rel: str) -> str:
    src = (ROOT / rel).read_text(encoding="utf-8")
    return ast.get_docstring(ast.parse(src)) or ""


# ---------------------------------------------------------------- ① theme.py 文件头


#: 2026-10-12 换成「拂晓蓝 + Slate」之后文件头点名的几格（计划第 7 条那张表）：主色、页面底、外壳、眼睛底盘。
#: 原先这里比的是 2026-09-15 那版深色「没动」的 16 格与 09-24 换掉的外壳色（#333333 → #10151f），
#: 那套口径 10-12 整体作废，留档在文件头「以下是 2026-09-24/25 的口径」那一节
_PALETTE_CLAIMS = {
    ("light", "accent.primary"): "#0958d9",     # blue-7
    ("dark", "accent.primary"): "#65a9f3",      # blueDark-8
    ("light", "accent.icon"): "#1677ff",        # blue-6 原色，只给图标
    ("light", "bg.app"): "#fcfcfd",             # slate-1
    ("dark", "bg.app"): "#18191b",              # slate-2
    ("light", "bg.chrome"): "#f0f0f3",          # slate-3
    ("dark", "bg.chrome"): "#111113",           # slate-1
    ("light", "eye.body"): "#0958d9",           # = 主色
    ("dark", "eye.body"): "#3c89e8",            # blueDark-7：主色那一档眼白压不过，退一档
}

#: 深色外壳色的来历链（文件头要写全）：#333333 灰 → 2026-09-24 冷深 #10151f → 2026-10-12 slate-1 #111113
_DARK_SHELL_HISTORY = ("#333333", "#1a2231", "#10151f", "#111113")


def test_theme_header_describes_the_dawn_blue_slate_palette() -> None:
    """文件头第一节要点名色阶来源（Ant Design 的 blue / blueDark、Radix 的 slate）与几格关键值，
    并且那几格在表里真是那个值；旧口径只许留档、不许当现状写。"""
    from bll.widgets import theme

    doc = theme.__doc__ or ""
    low = doc.lower()
    assert "底色一格没动、只换强调色" not in doc
    for name in ("Ant Design", "Radix", "slate", "拂晓蓝"):
        assert name in doc, f"文件头没点名色阶来源 {name}"
    for (mode, key), want in _PALETTE_CLAIMS.items():
        got = theme.tokens(mode)[key].lower()
        assert got == want, f"{mode} {key} 现在是 {got}，文件头 / 计划按 {want} 写的"
    for value in ("#0958d9", "#1677ff", "#65a9f3", "#3c89e8"):
        assert value in low, f"文件头没写出 {value}"
    # 色阶是从顶上四个常量引用的，不是手抄：每张表里主色、页面底都得等于色阶里对应那一档
    assert theme.LIGHT["accent.primary"] == theme._ANT_BLUE[6]          # noqa: SLF001
    assert theme.DARK["accent.primary"] == theme._ANT_BLUE_DARK[7]      # noqa: SLF001
    assert theme.LIGHT["bg.app"] == theme._SLATE_LIGHT[0]               # noqa: SLF001
    assert theme.DARK["bg.app"] == theme._SLATE_DARK[1]                 # noqa: SLF001


def test_theme_header_keeps_the_dark_shell_history_and_the_extra_tokens() -> None:
    from bll.widgets import theme

    doc = theme.__doc__ or ""
    low = doc.lower()
    for value in _DARK_SHELL_HISTORY:
        assert value in low, f"文件头没把深色外壳色的来历写全（缺 {value}）"
    assert theme.DARK["bg.chrome"].lower() == theme.DARK["bg.strip"].lower() == _DARK_SHELL_HISTORY[-1]
    # 侧栏那批 token 深色也有一份，文件头要说出来
    for key in ("bg.sidebar", "bg.search", "bg.chip", "bg.badge", "bg.disabled",
                "border.card", "shadow.base"):
        assert key in theme.DARK, f"DARK 表里没有 {key}"
    assert "深色也各配了一份" in doc, "文件头没说新增 token 深色也配了一份"


def _comment_above(rel: str, name: str) -> str:
    """模块里 ``name`` 那条顶层赋值紧上面那一行注释（没有就空串）。"""
    src = (ROOT / rel).read_text(encoding="utf-8")
    lines = src.splitlines()
    for node in ast.parse(src).body:
        target = getattr(node, "target", None) or (getattr(node, "targets", None) or [None])[0]
        if isinstance(target, ast.Name) and target.id == name:
            above = lines[node.lineno - 2].strip() if node.lineno >= 2 else ""
            return above if above.startswith("#") else ""
    raise AssertionError(f"{rel} 里找不到顶层的 {name}")


def test_theme_dark_table_comment_matches_default_mode_and_accent() -> None:
    """DARK 表上面那行注释原先写「深色（默认，工控绿黑）」：缺省早已是浅色，深色也早就不是绿。"""
    from bll.widgets import theme

    line = _comment_above("bll/widgets/theme.py", "DARK")
    assert line, "DARK 表上面没有那行分节注释了"
    assert "工控绿黑" not in line and "绿" not in line, (
        f"DARK 表上面那行还写着绿：{line}；深色的强调色现在是 {theme.DARK['accent.primary']}")
    if theme.DEFAULT_MODE != "dark":
        assert "默认" not in line and "缺省" not in line, (
            f"DARK 表上面那行说深色是默认，而 DEFAULT_MODE = {theme.DEFAULT_MODE!r}：{line}")
        assert "可选" in line, f"DARK 表上面那行没说深色是可选的：{line}"


# ---------------------------------------------------------------- ② reparse_files.py 文件头


def test_reparse_header_says_it_fetches_through_materialize() -> None:
    rel = "tools/reparse_files.py"
    doc = _module_doc(rel)
    src = (ROOT / rel).read_text(encoding="utf-8")
    assert "blobs.materialize(" in src, "reparse_files 已经不走 blobs.materialize 了，改文件头"
    # 查的是**当初那几句原话**（文件头可以把它们当来历提一句，但不许再当现状写）
    for old in ("按归档副本**重新解析**已登记的文件", "「拿归档副本重解析、结果写回原来那条档案」",
                "缺归档副本又找不到原件的"):
        assert old not in doc, (
            f"文件头还写着「{old}」，而 2026-09-12 起取件走 blobs.materialize（云端为真）")
    assert "blobs.materialize" in doc, "文件头没说取件经 blobs.materialize"


def test_reparse_header_says_list_and_dry_run_never_upload() -> None:
    """--list / --dry-run 一个字都不写库（2026-09-25 P9）：原先它们也走 materialize 的补传、回填
    files.oss_key，却当着人的面打印「一个字都不写」。现在只有 --apply 补传，文件头与取件函数的
    说明要跟这个口径一致（行为本身由 test_dry_run_and_list_never_upload_or_write 钉着）。"""
    doc = _module_doc("tools/reparse_files.py")
    for word in ("--apply", "补传", "--dry-run", "--list"):
        assert word in doc, f"文件头没说清只有 --apply 才补传（缺「{word}」）"
    fn_doc = _function_doc("tools/reparse_files.py", "_readable_copy")
    for word in ("may_upload", "补传", "--dry-run", "--apply"):
        assert word in fn_doc, f"_readable_copy 的说明没说清试跑不补传（缺「{word}」）"


def test_dry_run_and_list_never_upload_or_write(tmp_path, monkeypatch) -> None:
    """一份还没上云、本机有本体的文件：--list 与 --dry-run 跑完，files 表一个字节不变、
    upload_file 一次都没被调；--apply 才会走补传（这里云存储没配，补传如实失败）。"""
    import tools.reparse_files as rp
    from bll.store import blobs, db as db_mod, stores

    path = str(tmp_path / "t.db")
    conn = db_mod.connect(path)
    src = tmp_path / "料单.xls"
    src.write_bytes(b"not-really-a-sheet" * 8)
    stores.register_file(conn, src_path=src, kind="material_xls", order_id=None)
    conn.commit()

    def snapshot():
        c = db_mod.connect(path)
        try:
            return [tuple(r) for r in c.execute("SELECT * FROM files ORDER BY id")]
        finally:
            c.close()

    before = snapshot()
    conn.close()
    calls = []
    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: calls.append(a) or (False, "云存储没配"))
    monkeypatch.setattr(rp, "_connect", lambda: db_mod.connect(path))   # main 用完会关

    rp.main(["--list"])
    rp.main(["--dry-run"])
    assert calls == [], "试跑 / 列清单调了补传"
    assert snapshot() == before, "试跑 / 列清单改了 files 表"
    rp.main(["--apply"])
    assert calls, "--apply 应当走补传那一步"


def test_dry_run_skips_url_only_rows_instead_of_calling_them_failures(tmp_path, monkeypatch, capsys) -> None:
    """还没上云、只有取件网址的行：--apply 会从网址取件并补传，试跑不去取——按「跳过」算，
    不能打「取不到文件」、不能计进「没处理成」、退出码不能是 1（P9 复核查出）。"""
    import hashlib

    import tools.reparse_files as rp
    from bll.store import blobs, db as db_mod

    path = str(tmp_path / "t.db")
    conn = db_mod.connect(path)
    # 只有取件网址的行（插件 erp-assistant 写的那种；原先由若依同步的 `stores.register_url_file` 写，
    # 2026-10-14 随若依弃用删了）：sha256 是 URL 的哈希，没有 oss_key
    url = "https://example.invalid/a.xls"
    conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status, parsed_json,"
        " doc_kind, customer) VALUES(?,?,?,?,?,?,?,?,?)",
        (None, hashlib.sha256(url.encode("utf-8")).hexdigest(), url, "", "other", "registered", "{}",
         "drawing", ""))
    conn.commit()
    conn.close()
    calls = []
    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: calls.append(a) or (False, "云存储没配"))
    monkeypatch.setattr(rp, "_connect", lambda: db_mod.connect(path))

    assert rp.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert rp.URL_DEFERRED in out and "取不到文件" not in out and "没处理成" not in out
    rp.main(["--list"])
    assert "只有取件网址" in capsys.readouterr().out
    assert calls == []
    rp.main(["--apply"])
    assert calls, "--apply 应当从网址取件并补传"


def _function_doc(rel: str, name: str) -> str:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_docstring(node) or ""
    raise AssertionError(f"{rel} 里找不到函数 {name}")


# ---------------------------------------------------------------- ③ 常用功能（kb_entries）

def test_nobody_reads_or_writes_the_common_actions_any_more() -> None:
    """常用功能 2026-10-08 整个删了：生产代码里除了 `kb_entries.move_notes_to_knowledge`（把老的罕见情况挪进公司知识）
    之外，没有一处再读写 kb_entries（表本身还在，老客户端核它，等整批退役）。"""
    sql = re.compile(r"(FROM|INTO|UPDATE)\s+kb_entries|[\"']kb_entries[\"']")
    users = {_rel(p) for p, src in _prod_sources() if sql.search(src)}
    allowed = {"bll/store/kb_entries.py", "bll/store/db.py"}
    assert users <= allowed, f"又有地方碰 kb_entries 了：{sorted(users - allowed)}"
    assert not (ROOT / "bll/store/kb_actions.py").exists() and not (ROOT / "activity/kb_activity.py").exists()


# ---------------------------------------------------------------- ④ CLAUDE.md「视觉风格」那一句

_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_MSGBOX_SITE = re.compile(r"QMessageBox\(|QMessageBox\.(question|warning|information|critical|about)\(")


def _visual_section() -> str:
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    start = text.index("\n## 视觉风格")
    nxt = text.find("\n## ", start + 1)
    return text[start: nxt if nxt != -1 else len(text)]


def test_claude_md_counts_the_remaining_message_boxes_right() -> None:
    sites = {}
    for p, src in _prod_sources():
        n = sum(1 for line in src.splitlines()
                if _MSGBOX_SITE.search(line) and not line.lstrip().startswith("#"))
        if n:
            sites[_rel(p)] = n
    section = _visual_section()
    m = re.search(r"还剩(\d+|[零一二两三四五六七八九十])处没换", section)
    assert m, "CLAUDE.md「视觉风格」一节找不到「还剩 N 处没换」那一句"
    said = int(m.group(1)) if m.group(1).isdigit() else _CN_NUM[m.group(1)]
    assert said == sum(sites.values()), (
        f"CLAUDE.md 说 QMessageBox 还剩 {said} 处，代码里实有 {sum(sites.values())} 处：{sites}")
    for rel in sites:
        assert rel.rsplit(".", 1)[0] in section, f"CLAUDE.md 那一句没点名 {rel}"
