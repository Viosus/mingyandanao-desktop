"""工具与验证动作的护栏：**验证动作不许改生产数据**、排查脚本与自检用同一份菜单名单、
Win7 构建脚本不许拿坏掉的 .git 去盖好的。

2026-09-24 迁仓时补（E 盘文件系统损坏，仓库搬到 D:\\明言大脑电脑版）。当天查出三处口子：

1. `tools/win7_click_sweep.py` / `win7_dialog_sweep.py` 建 MainWindow 之前**没隔离库**。
   两个脚本都把每一页 `_go` 一遍，而接单页 refresh() 里有「无号单自动补 LS 号」这条写操作
   ——2026-09-11 一次 `--selftest` 就这样改了公司云库 84 张单的合同号。自检当天堵上了，
   这两个脚本一直开着：构建树的 data_root 指着真数据、机器登录着，跑一次排查就是一次生产写入。
2. 两个脚本与 `main.py --selftest` **各抄一份弹出菜单名单**（这边四条、那边五条），
   改版时各改各的必然漏。现在只有 `main.selftest_menu_targets(window)` 一份。
3. `tools/build_win7.ps1` 的 `/MIR` 连 .git 一起镜像到 `C:\\erpf7\\src`，于是得防「坏 .git 盖掉好 .git」。
   2026-10-04 起发版改成从提交建工作树（`C:\\erpf7\\wt`），.git 不再镜像、那套体检也就撤了；
   `-SyncOnly` 那条开发同步不带 .git。

另外把 `转格式记录.log` 也隔离进沙盒：之前每跑一遍全套测试都往真实 data_root 追加几十条
测试产生的回执（同 conftest 里 ui.yaml / 真库 / 取件缓存那三回是一类伤害）。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8-sig")


def test_both_sweeps_isolate_the_database_before_building_the_window() -> None:
    """排查脚本先隔离库、后建窗口——顺序反了等于没隔离（建页就会连库）。"""
    for rel in ("tools/win7_click_sweep.py", "tools/win7_dialog_sweep.py"):
        src = _src(rel)
        body = src[src.index("def main("):]
        assert "_isolate_db_for_selftest()" in body, f"{rel} 没有隔离库"
        assert body.index("_isolate_db_for_selftest()") < body.index("MainWindow()"), \
            f"{rel} 在建 MainWindow 之后才隔离库，建页那一刻已经连上真库了"


def test_click_sweep_uses_the_same_menu_list_as_selftest() -> None:
    """弹出菜单名单只有一份：click sweep 从 main.selftest_menu_targets 取，不再手抄。"""
    src = _src("tools/win7_click_sweep.py")
    assert "selftest_menu_targets(window)" in src
    assert "_show_more" not in src, "click sweep 里又手抄了菜单入口，改版时两边会各改各的"


def test_selftest_uses_the_shared_menu_list() -> None:
    src = _src("main.py")
    body = src[src.index("def _selftest_menus("):]
    body = body[:body.index("\ndef ")]
    assert "selftest_menu_targets(window)" in body


def test_every_selftest_menu_target_resolves_on_a_real_window() -> None:
    """名单上每一条都取得到、都是可调用的——取不到要抛，不许静默跳过（空闸门）。"""
    import main
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        targets = main.selftest_menu_targets(win)
        assert len(targets) >= 5
        labels = [label for label, _ in targets]
        assert len(set(labels)) == len(labels), "名单里有重复的条目"
        for label, fn in targets:
            assert callable(fn), f"「{label}」的入口不可调用"
    finally:
        win.close()


def test_selftest_menu_targets_raises_when_an_entry_is_missing() -> None:
    """接口改名时要让自检失败，而不是少测一个菜单还报绿。"""
    import pytest

    import main

    class _Bare:
        _pages: dict = {}

    with pytest.raises(RuntimeError, match="自检找不到"):
        main.selftest_menu_targets(_Bare())


def _step(src: str, needle: str) -> int:
    """脚本里某一步**代码**的位置（跳过注释行，注释里常常提到同样的字样）。"""
    pos = 0
    for line in src.splitlines(keepends=True):
        if needle in line and not line.lstrip().startswith("#"):
            return pos + line.index(needle)
        pos += len(line)
    raise AssertionError(f"build_win7.ps1 里找不到这一步：{needle}")


def _sync_block(src: str) -> str:
    """-SyncOnly 那个分支（到它的 `exit 0` 为止）。"""
    start = _step(src, "if ($SyncOnly)")
    return src[start:start + src[start:].index("    exit 0")]


def test_build_win7_release_builds_a_commit_in_a_worktree() -> None:
    """发版从提交建工作树（2026-10-04 F4-12）：不再镜像 .git、不再前后各 fsck、不再挪真配置。

    打的是**提交**不是共用工作树，别的会话没写完的改动进不了包；工作树在 ASCII 路径下
    （PySide2 装在中文路径下 QApplication 一构造就 0xC0000409）。"""
    src = _src("tools/build_win7.ps1")
    # 构建根缺省先认 D:\erpf7、没有 venv 再退到 C:\erpf7（2026-10-23 开发机的 C:\erpf7 被清掉、重建到 D 盘）
    assert '[string]$AsciiRoot = ""' in src
    assert '$AsciiRoot = "D:\\erpf7"' in src and '$AsciiRoot = "C:\\erpf7"' in src
    assert src.index('$AsciiRoot = "D:\\erpf7"') < src.index('$AsciiRoot = "C:\\erpf7"')
    assert 'if (-not $Venv) { $Venv = Join-Path $AsciiRoot "venv" }' in src
    assert '$wt   = Join-Path $AsciiRoot "wt"' in src
    assert '[string]$Commit    = "HEAD"' in src
    release = src[_step(src, "if ($SyncOnly)") + len(_sync_block(src)):]
    assert 'rev-parse --verify "$Commit^{commit}"' in release
    assert "worktree add --detach $wt $head" in release
    assert _step(src, "worktree add --detach $wt $head") < _step(src, "PyInstaller ERPF_win7.spec")
    assert "robocopy $repo" not in release, "发版那一段不许再从共用工作树镜像源码"
    code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    for gone in ("fsck", "config_kept", "Assert-GitHealthy"):
        assert gone not in code, f"{gone}：工作树模式下用不着了，别留着没人调用的半套"


def test_build_win7_verifies_the_package_before_handing_it_back() -> None:
    """打完先跑 verify_dist（模板、密钥、离屏自检、DLL 闭包，写检查戳），过了才取回给 ISCC。"""
    src = _src("tools/build_win7.ps1")
    build = _step(src, "PyInstaller ERPF_win7.spec")
    verify = _step(src, "verify_dist.py\") --variant win7")
    copy_back = _step(src, "& robocopy $dist $OutDist /MIR")
    assert build < verify < copy_back
    assert "if ($LASTEXITCODE -ne 0) { throw" in src[verify:copy_back], "检查没过要停下，不许取回产物"
    code = [line for line in src.splitlines() if not line.lstrip().startswith("#")]
    assert not [line for line in code if "--selftest" in line], \
        "冻结自检归 verify_dist 跑（它把 data_root 指到临时目录），脚本里别再自己起一遍"


def test_build_win7_sync_only_mirrors_the_tree_without_git_or_real_configs() -> None:
    """-SyncOnly 还在（三关要跑**没提交**的改动，提交建的工作树做不到）；不带 .git、不带真配置，
    在建工作树、PyInstaller 之前就停。"""
    src = _src("tools/build_win7.ps1")
    assert re.search(r"\[switch\]\$SyncOnly", src)
    sync = _step(src, "if ($SyncOnly)")
    assert sync < _step(src, "worktree add --detach") < _step(src, "PyInstaller ERPF_win7.spec")
    block = _sync_block(src)
    exclude_line = next(line for line in block.splitlines() if line.strip().startswith("$exclude"))
    assert "'.git'" in exclude_line, "开发同步不带 .git"
    assert "/XD $exclude $cfgSrc" in block, "config 整个交给单独那一段，/MIR 不碰它"
    # git 忽略的（真实客户单据、发信口令）不带过去、构建树里已有的撤掉（2026-10-04）
    assert "ls-files --others --ignored --exclude-standard" in block
    assert "'规则用'" in block and "$xdIgnored" in block and "$xfIgnored" in block
    # config 按名字从工作树取模板形状的文件（2026-10-04 复核）：按 ls-files 取的话，
    # 没提交的新提示词过不去，读它的代码却过去了——-SyncOnly 就是为了带上没提交的改动
    block_code = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("#"))
    assert not [line for line in block_code.splitlines() if "ls-files" in line and "--ignored" not in line], \
        "config 不按 git ls-files 取（没提交的模板会漏）；ls-files 只用来列 git 忽略的东西"
    copy_filter = next(line for line in block.splitlines() if "Where-Object" in line and "-like" in line)
    assert "'*.example.yaml'" in copy_filter and "'prompt_*.md'" in copy_filter
    stale = next(line for line in block.splitlines() if "-notcontains" in line)
    assert "'*.example.yaml'" in stale and "'prompt_*.md'" in stale, "删旧模板与拷模板同一套名字判据"
    assert "Remove-Item -LiteralPath $srcGit -Recurse" in block, "src 里过期的 .git 镜像要撤掉"
    assert "Move-Item" not in block, "不再把真配置挪来挪去"


def test_build_win7_checks_git_and_repo_root_first() -> None:
    """git 找不到不许空过；仓库根按脚本位置取（从 tools\\ 里跑时当前目录不是仓库根）。"""
    src = _src("tools/build_win7.ps1")
    assert _step(src, "Get-Command git") < _step(src, "if ($SyncOnly)")
    assert "$repo = Split-Path $PSScriptRoot -Parent" in src
    assert "(Get-Location).Path" not in src


def test_build_win7_keeps_its_bom() -> None:
    """PowerShell 5.1 见不到 BOM 就按 GBK 解析，中文注释直接抛 ParserError（2026-09-09 撞过）。"""
    assert (ROOT / "tools" / "build_win7.ps1").read_bytes()[:3] == b"\xef\xbb\xbf"


def test_convert_log_never_lands_in_the_real_data_root() -> None:
    """跑测试时 `转格式记录.log` 落沙盒，绝不追加到开发机的真数据盘。"""
    from bll.config import data_root
    from bll.formats import convert_log

    path = convert_log.log_path()
    assert path is not None
    try:
        real = data_root().resolve()
    except OSError:
        return
    assert real not in path.resolve().parents, f"测试的转格式回执写进了真数据盘：{path}"


# ---------------------------------------------------------------- Win7 模态那一关的名单（P9）
#
# doc 21 §4.3 与改版验收审计都点名：整理页「逐格核对识别结果」（识别件转换前挡着的那一扇，
# **风险最高**——它是铁律 1/2/3 的人工防线）与 `PdfPreviewDialog` 不在 `win7_dialog_sweep.py`
# 的名单里；后者原先在 Win7 上走不到（QtPdf 有意缺失，2026-10-12 起换成 pdfium、Win7 也有了），但名单里连一行说明都没有。

class _CloseModals:
    """照排查脚本的做法：三个定时器把活着的模态关掉，顺手记下关掉的是哪一扇（`seen`）。

    用得着 `with`：**离开时把没到点的定时器停掉**。用 `QTimer.singleShot` 的话，上一条用例
    剩下的 260 / 600 毫秒那两个会在下一条用例的模态里到点，把窗关掉、记进上一条的名单，
    这一条自己的名单反而是空的（实测撞到：单跑绿、整份跑红）。"""

    def __init__(self) -> None:
        self.seen: list = []
        self._timers: list = []

    def _close(self) -> None:
        for _ in range(8):
            w = QApplication.activeModalWidget()
            if w is None:
                return
            self.seen.append(w.windowTitle())
            w.reject() if hasattr(w, "reject") else w.close()

    def __enter__(self) -> "_CloseModals":
        from PySide6.QtCore import QTimer

        for ms in (80, 260, 600):
            t = QTimer()
            t.setSingleShot(True)
            t.timeout.connect(self._close)
            t.start(ms)
            self._timers.append(t)
        return self

    def __exit__(self, *_exc) -> None:
        for t in self._timers:
            t.stop()


def test_dialog_sweep_really_pops_the_scan_review_dialog() -> None:
    """逐格核对窗走真入口 `_ensure_reviewed`、真 exec 到，关掉之后整理页原样复位。"""
    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    win = MainWindow()
    try:
        fmt = win._pages["format"]                                    # noqa: SLF001
        before = (fmt._source_path, fmt._table_data, fmt._reviewed_for,  # noqa: SLF001
                  fmt._exec_dialogs)                                   # noqa: SLF001
        label, run = sweep.review_dialog_case(fmt)
        assert "逐格核对识别结果" in label
        with _CloseModals() as closer:
            run()
        assert "逐格核对识别结果" in closer.seen, f"核对窗没有真弹出来：{closer.seen}"
        after = (fmt._source_path, fmt._table_data, fmt._reviewed_for,   # noqa: SLF001
                 fmt._exec_dialogs)                                    # noqa: SLF001
        assert after == before, "排查用的假数据要清干净，别留在整理页上"
        assert fmt._grid.rowCount() == 0                              # noqa: SLF001
        assert not fmt._photo.has_image()                             # noqa: SLF001
    finally:
        win.close()


def test_dialog_sweep_review_case_fails_when_it_would_run_empty() -> None:
    """入口早退、窗根本没弹时要报错——「删除合同号」那条空跑了很久没人发现，不许再来一次。"""
    import pytest

    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    win = MainWindow()
    try:
        fmt = win._pages["format"]                                    # noqa: SLF001
        fmt._ensure_reviewed = lambda: False                          # noqa: SLF001
        _label, run = sweep.review_dialog_case(fmt)
        with pytest.raises(RuntimeError, match="没弹出来"):
            run()
    finally:
        win.close()


def _no_external_programs(monkeypatch) -> None:
    """预览没建起来时核对页会退回系统程序——排查与测试绝不替人打开外部程序。"""
    import bll.files_open as files_open

    def refuse(*_a, **_k):
        raise RuntimeError("走到了系统程序那条退路")

    monkeypatch.setattr(files_open, "open_at_page", refuse)
    monkeypatch.setattr(files_open, "open_file", refuse)


def test_dialog_sweep_pdf_preview_really_shows_where_pdfium_exists(monkeypatch, tmp_path) -> None:
    """有 PDF 渲染库（pdfium，两份包都带；2026-10-12 起 Win7 也有）：走核对页「跳到某页并点亮」那条真入口，
    看那扇右半屏预览窗真露面（2026-12-16 起不模态，不 exec），跑完收掉。"""
    import pytest

    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep
    from ui.widgets.pdf_viewer import available

    if not available()[0]:
        pytest.skip("这台机器缺 PDF 渲染库，下一条用例管降级那一半")
    _no_external_programs(monkeypatch)
    win = MainWindow()
    try:
        check = win._pages["check"]                                   # noqa: SLF001
        check._exec_dialogs = False                                   # noqa: SLF001  排查自己会打开
        label, run, modal = sweep.pdf_preview_entry(check, tmp_path)
        assert modal and "PDF 预览" in label
        shown: list = []
        real = sweep._half_preview_shown                              # noqa: SLF001
        monkeypatch.setattr(sweep, "_half_preview_shown", lambda what: shown.append(real(what)) or shown[-1])
        run()
        assert shown and shown[0].startswith("预览："), f"PDF 预览没有真露面：{shown}"
        from ui.widgets import half_preview

        assert half_preview.current() is None, "跑完那扇预览窗没收"
        assert check._exec_dialogs is False                           # noqa: SLF001  借完还原
    finally:
        win.close()


def test_dialog_sweep_pdf_case_fails_when_it_would_run_empty(monkeypatch, tmp_path) -> None:
    """核对页那条入口早退、预览窗根本没露面时要报错，不许空跑报绿。"""
    import pytest

    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep
    from ui.widgets.pdf_viewer import available

    if not available()[0]:
        pytest.skip("这台机器缺 PDF 渲染库，没有模态那一半")
    _no_external_programs(monkeypatch)
    win = MainWindow()
    try:
        check = win._pages["check"]                                   # noqa: SLF001
        check._open_plan = lambda plan: ""                            # noqa: SLF001
        _label, run, _modal = sweep.pdf_preview_entry(check, tmp_path)
        with pytest.raises(RuntimeError, match="没弹出来"):
            run()
    finally:
        win.close()


def test_dialog_sweep_says_so_when_pdf_preview_is_degraded(monkeypatch, tmp_path) -> None:
    """缺 PDF 渲染库（pypdfium2 装不上）：不弹、不算模态入口，但**要登记一行说明**，而不是静默不登记。"""
    import ui.widgets.pdf_viewer as pdf_viewer
    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    why = "这台机器缺少 PDF 渲染库，改用系统程序打开。"
    monkeypatch.setattr(pdf_viewer, "available", lambda: (False, why))
    _no_external_programs(monkeypatch)
    win = MainWindow()
    try:
        label, run, modal = sweep.pdf_preview_entry(win._pages["check"], tmp_path)  # noqa: SLF001
        assert not modal and "PDF 预览" in label
        note = run()
        assert "走降级、不弹" in note and why in note
    finally:
        win.close()


def test_dialog_sweep_registers_both_and_prints_the_degraded_note() -> None:
    """main() 真把这两条登记进去，降级那一条的说明印在「点了 N 个模态入口」后面。"""
    src = _src("tools/win7_dialog_sweep.py")
    body = src[src.index("def main("):]
    assert "review_dialog_case(fmt)" in body
    assert "pdf_preview_entry(" in body
    assert "本来就不弹" in body
    # 2026-10-12：图片走同一扇预览窗、Excel 页「保存会丢东西」那一问，两条也要在名单上
    assert "image_preview_entry(" in body
    assert "excel_lossy_save_case(" in body
    # 2026-11-13：「其他」那条放空白表之后问单据类型那扇窗也要在名单上
    assert "custom_kind_case(" in body


def test_dialog_sweep_image_preview_really_shows(monkeypatch, tmp_path) -> None:
    """图片预览（不依赖渲染库；2026-12-16 起进右半屏那扇不模态的预览窗）：走核对页 `_open_plan(kind="image")` 真入口，
    看它真露面，跑完收掉。"""
    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    _no_external_programs(monkeypatch)
    win = MainWindow()
    try:
        check = win._pages["check"]                                   # noqa: SLF001
        check._exec_dialogs = False                                   # noqa: SLF001  排查自己会打开
        label, run = sweep.image_preview_entry(check, tmp_path)
        assert "图片预览" in label
        shown: list = []
        real = sweep._half_preview_shown                              # noqa: SLF001
        monkeypatch.setattr(sweep, "_half_preview_shown", lambda what: shown.append(real(what)) or shown[-1])
        run()
        assert shown and shown[0].startswith("预览："), f"图片预览没有真露面：{shown}"
        from ui.widgets import half_preview

        assert half_preview.current() is None, "跑完那扇预览窗没收"
        assert check._exec_dialogs is False                           # noqa: SLF001  借完还原
    finally:
        win.close()


def test_dialog_sweep_image_case_fails_when_it_would_run_empty(monkeypatch, tmp_path) -> None:
    """核对页那条入口早退、图片预览窗根本没露面时要报错，不许空跑报绿。"""
    import pytest

    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    _no_external_programs(monkeypatch)
    win = MainWindow()
    try:
        check = win._pages["check"]                                   # noqa: SLF001
        check._open_plan = lambda plan: ""                            # noqa: SLF001
        _label, run = sweep.image_preview_entry(check, tmp_path)
        with pytest.raises(RuntimeError, match="没弹出来"):
            run()
    finally:
        win.close()


def test_dialog_sweep_excel_lossy_save_really_asks(tmp_path) -> None:
    """Excel 页「保存会丢东西」那一问真 exec 到；取消之后文件没被写、改动还在；跑完页面复位。"""
    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    win = MainWindow()
    try:
        excel = win._pages["excel"]                                   # noqa: SLF001
        before = (excel._path, excel._file_id, excel._exec_dialogs)   # noqa: SLF001
        label, run = sweep.excel_lossy_save_case(excel, tmp_path)
        assert "保存会丢掉" in label
        with _CloseModals() as closer:
            run()
        assert closer.seen, "「保存会丢东西」的确认框没有真弹出来"
        assert (excel._path, excel._file_id, excel._exec_dialogs) == before   # noqa: SLF001
        assert not excel._dirty                                       # noqa: SLF001
    finally:
        win.close()


def test_dialog_sweep_excel_lossy_case_fails_when_it_would_run_empty(tmp_path) -> None:
    """保存那一步早退（没弹确认框）时要报错，不许空跑报绿。"""
    import pytest

    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    win = MainWindow()
    try:
        excel = win._pages["excel"]                                   # noqa: SLF001
        excel._save = lambda: None                                    # noqa: SLF001
        _label, run = sweep.excel_lossy_save_case(excel, tmp_path)
        with pytest.raises(RuntimeError, match="没弹出来"):
            run()
    finally:
        win.close()


def test_dialog_sweep_really_pops_the_custom_kind_dialog() -> None:
    """「其他」那条放空白表之后问单据类型那扇窗（2026-11-13 加）：走真入口 `_ask_custom_kind`、真 exec 到、
    点了「订单」入口回 order；跑完整理页的开关复位。"""
    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    win = MainWindow()
    try:
        fmt = win._pages["format"]                                    # noqa: SLF001
        before = fmt._exec_dialogs                                    # noqa: SLF001
        label, run = sweep.custom_kind_case(fmt)
        assert "是什么单据" in label
        with _CloseModals() as _closer:
            run()                                                     # 自己点「订单」、没弹出来 / 回错都当场抛
        assert fmt._exec_dialogs == before                            # noqa: SLF001
    finally:
        win.close()


def test_after_the_per_test_patches_are_undone_nothing_reaches_the_real_disk_or_model(monkeypatch) -> None:
    """2026-09-28 发 0.9.0 前查实：会话收尾 `processEvents()` 时，前面用例留下的核对页计时器照样会响，
    而那时每个用例的 monkeypatch 都撤了——读到真模型配置、起 AI 核对、往真数据盘写知识日志。
    conftest 的 `pytest_configure` 装了会话级兜底：这里把本用例的补丁全撤掉，看落回来的是不是兜底。"""
    import tests.conftest as conftest
    from bll.ai import llm_client
    from bll.formats import convert_log
    from bll.knowledge import knowledge_log, snapshot
    from bll.todos import local_store

    monkeypatch.undo()                                  # 模拟「用例已经收尾」
    sandbox = conftest.SESSION_SANDBOX
    assert sandbox is not None and sandbox.is_dir()
    assert llm_client.load_llm_config().get("mock") is True
    for path in (knowledge_log.log_path(), snapshot.path(), convert_log.log_path(), local_store.path()):
        assert Path(path).parent == sandbox, path
    import bll.config as cfg_mod
    import bll.store.blobs as blobs_mod
    import bll.store.db as db_mod
    from bll.brain import cache as brain_cache

    assert db_mod.load_db_config() == {"engine": "sqlite"}             # 连不到公司云库
    for path in (cfg_mod.user_config_dir(), db_mod.default_db_path(), blobs_mod.cache_root(), brain_cache._root()):
        assert sandbox in Path(path).parents, path
