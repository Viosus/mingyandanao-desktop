"""改名护栏：明之言ERPF系统 → 明言大脑电脑版（2026-09-24 用户：「erpf 不再用这个名字，
而是明言大脑电脑版」）。

口径是 memory「改名就是改名」：**只换显示出来的字**，不碰任何稳定标识——
数据目录缺省名、erpf.db、表前缀 erpf_、OSS 前缀、/erpf-private、发版文件名、AppId、
ERPF.exe、spec / iss 文件名、DXF 图层名都不动。改了它们，已装的机器就找不到自己的数据、
升级装出第二份程序、网页上的下载链接断掉。

这里锁两边：该换的换干净了，不该换的一个没动。
另外锁一个改名带出来的真 bug：关于页「出品」原先是 `APP_NAME[:3] + "公司"`，
名字一换就成了「明言大公司」。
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

_OLD = "明之言ERPF系统"


def _text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8-sig")


def test_display_names() -> None:
    from bll.version import AI_NAME, APP_NAME, APP_TITLE, VENDOR_NAME

    assert APP_NAME == "明言大脑电脑版"
    assert VENDOR_NAME == "明之言"
    assert AI_NAME == "明言AI"
    assert APP_TITLE.startswith(APP_NAME)


def test_about_page_names_the_vendor_not_a_slice_of_the_app_name() -> None:
    """「出品」那一格是公司名。原先切 APP_NAME 前三个字，改名后会变成「明言大公司」。"""
    from activity.about_activity import AboutActivity

    page = AboutActivity()
    page.refresh()
    grid = page._grids["app"]                          # noqa: SLF001
    rows = {}
    for r in range(grid.rowCount()):
        lab, val = grid.itemAtPosition(r, 0), grid.itemAtPosition(r, 1)
        if lab is not None and val is not None:
            rows[lab.widget().text()] = val.widget().text()
    assert rows.get("出品") == "明之言公司"
    assert rows.get("名称", "").startswith("明言大脑电脑版")


def test_shell_and_entry_no_longer_say_the_old_name() -> None:
    for rel in ("main.py", "activity/main_window.py", "activity/about_activity.py"):
        assert _OLD not in _text(rel), f"{rel} 里还写着旧名字"


def test_crash_path_literal_matches_app_name() -> None:
    """启动失败那条路**故意写字面量**（坏掉的可能正是 bll，不能 import），所以要锁它与 APP_NAME 一致。"""
    from bll.version import APP_NAME

    src = _text("main.py")
    body = src[src.index("def _say_startup_failed("):]
    body = body[:body.index("\ndef ")]
    # 两处：提示正文开头与原生弹窗的标题栏。只查「有一处」的话另一处漂了照样绿
    assert body.count(f'"{APP_NAME}') >= 2, "崩溃提示里的名字与 APP_NAME 对不上"


def test_the_ai_knows_its_new_name() -> None:
    from bll.ai.chat_service import _FALLBACK_PROMPT
    from bll.version import AI_NAME, APP_NAME

    first = _text("config/prompt_chat.md").splitlines()[0]
    assert APP_NAME in first and AI_NAME in first
    assert APP_NAME in _text("config/prompt_check_ai.md").splitlines()[0]
    assert APP_NAME in _FALLBACK_PROMPT and AI_NAME in _FALLBACK_PROMPT


def test_installers_change_the_display_name_but_keep_every_identifier() -> None:
    from bll.version import APP_NAME

    expected_ids = {
        "erpf.iss": "{{48442AFC-498A-44BE-B980-F4EAB473DDBD}",
        "erpf_win7.iss": "{{7C3E1B94-2D6A-4F58-9E10-5A7B3C8D0F21}",
    }
    for name, app_id in expected_ids.items():
        iss = _text(f"installer/{name}")
        assert f'#define AppDisplayName "{APP_NAME}"' in iss, name
        assert f"AppId={app_id}" in iss, f"{name} 的 AppId 变了——升级会装出第二份程序"
        assert '#define AppName        "ERPF"' in iss, f"{name}：安装包文件名 ERPF-Setup-* 靠它"
        assert '#define AppExe         "ERPF.exe"' in iss, f"{name}：exe 名不许变"
        # 开始菜单：**不沿用上一次的程序组**（缺省沿用时新快捷方式会建进旧名字的文件夹里，
        # 旧名字永远留在开始菜单上），旧文件夹里那枚快捷方式与空文件夹显式删掉；桌面那枚同理
        assert "UsePreviousGroup=no" in iss, name
        assert "[InstallDelete]" in iss, name
        assert r'"{autoprograms}\明之言ERPF系统\明之言ERPF系统.lnk"' in iss, name
        assert r'Type: dirifempty; Name: "{autoprograms}\明之言ERPF系统"' in iss, name
        assert r'"{autodesktop}\明之言ERPF系统.lnk"' in iss, name
    # 安装目录：Win10 版**写死旧目录名**（装机文档、first_run_setup 都指着它），Win7 版是 ASCII
    assert r"DefaultDirName={autopf}\明之言ERPF系统" in _text("installer/erpf.iss")
    assert r"DefaultDirName={autopf}\MZY-ERPF" in _text("installer/erpf_win7.iss")


def test_stable_identifiers_are_untouched() -> None:
    """改名不许碰的那些：已装机器的数据、共用库、云存储、服务器路径、交付图纸里的名字。"""
    import bll.auth.service as auth_service
    import bll.config as cfg
    from bll.auth import company_provision, plant_provision, provision
    from bll.dwg import numbering_plan
    from bll.formats import pdf_cn
    from bll.store import dbapi, order_ops
    from bll.store.oss import OssConfig

    assert cfg._DEFAULT_DATA_ROOT == "D:/明之言ERPF系统_data"          # noqa: SLF001
    # 账号那边 2026-10-04 起不再自带一份缺省盘符，凭据位置的缺省数据盘借 `bll.config.data_root()`
    # ——缺省值只剩上面那一份，不许再长出第二份
    assert not hasattr(auth_service, "_DEFAULT_DATA_ROOT")
    assert dbapi.DEFAULT_PREFIX == "erpf_"
    assert order_ops._NUMBER_LOCK == "erpf_assign_order_no", "新旧版本并存时要抢同一把锁"  # noqa: SLF001
    assert OssConfig.key_prefix == "erpf/blobs/"
    # 服务器私有目录的路径：登录那条路真正在取的是 `provision._BUNDLE`（2026-10-04 起各模块的
    # `_FETCH_PATH` 常量随单份取配置的老路删了，原先这里盯的是那几个没人用的常量）
    bundle = {target: remote for _what, remote, target in provision._BUNDLE}  # noqa: SLF001
    for name in ("auth", "db", "oss", "llm", "company", "plant"):
        assert bundle[f"{name}.yaml"] == f"/erpf-private/{name}.yaml"
    assert company_provision.FETCH_PATH == "/erpf-private/company.yaml"
    assert plant_provision.FETCH_PATH == "/erpf-private/plant.yaml"
    assert pdf_cn.FONT_NAME == "ERPF-CJK"
    assert numbering_plan.LAYER_OUTLINE == "ERPF-轮廓" and numbering_plan.LAYER_TITLE == "ERPF-标题栏"
    assert 'root / "erpf.db"' in _text("bll/store/db.py")
    assert re.search(r'name="ERPF"', _text("ERPF.spec"))


#: 字符串里允许出现裸「ERPF」的地方（它们是标识，不是给人看的字）
_BARE_ERPF_ALLOWED = {
    ("bll/dwg/service.py", "ERPF"),      # 探针图里写的一行字，只用来验 ODA 通道读得回来
}


def _docstring_nodes(tree) -> set:
    import ast

    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant) and isinstance(
                    body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def test_no_bare_erpf_in_strings_people_or_the_ai_see() -> None:
    """界面与 AI 看得到的字里不许再有裸词「ERPF」（改成了「本程序」那 7 处就锁在这儿）。

    只扫**字符串常量**（跳过 docstring 与注释——历史留档里的 ERPF 照旧），
    后面紧跟 `-` `.` `_` `/` 的是标识（ERPF-轮廓、ERPF.exe、ERPF_TEST_MYSQL、路径），放行。
    """
    import ast

    # 前面是「明之言」的是旧全名（缺省数据目录 D:/明之言ERPF系统_data 这类路径标识），
    # 旧全名归上面 test_no_old_name_left_in_display_text 管，这里只抓裸词
    bare = re.compile(r"(?<!明之言)ERPF(?![-._/])")
    offenders = []
    for folder in ("activity", "ui", "bll"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            docs = _docstring_nodes(tree)
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and id(node) not in docs and bare.search(node.value)
                        and (rel, node.value) not in _BARE_ERPF_ALLOWED):
                    offenders.append(f"{rel}:{node.lineno}: {node.value[:60]}")
    assert not offenders, "还有给人或 AI 看的字写着 ERPF：\n" + "\n".join(offenders)


#: 旧名字**允许**留着的地方：它们是路径或标识，不是显示文字
_ALLOWED_OLD = (
    "D:/明之言ERPF系统_data",          # 缺省数据目录（已装机器的数据在这儿）
    r"{autopf}\明之言ERPF系统",         # Win10 安装目录
    r"{autoprograms}\明之言ERPF系统",   # 升级时删掉的旧开始菜单文件夹
    r"明之言ERPF系统.lnk",              # 升级时删旧快捷方式
    "Program Files/明之言ERPF系统",     # 装机向导里的真实安装路径
    "明之言ERPF系统_data",              # 装机向导的路径示例
)

#: 会被人看到的文件：显示文字里不许再有旧名字
_DISPLAY_FILES = (
    "main.py", "activity/main_window.py", "activity/about_activity.py",
    "bll/version.py", "bll/ai/chat_service.py",
    "config/prompt_chat.md", "config/prompt_check_ai.md",
    "tools/publish_release.py", "tools/first_run_setup.py",
    "installer/erpf.iss", "installer/erpf_win7.iss",
    "build_installer.bat", "启动.bat", "启动（看报错）.bat", "README.md",
    "docs/使用手册.md",
)


def test_no_old_name_left_in_display_text() -> None:
    offenders = []
    for rel in _DISPLAY_FILES:
        for n, line in enumerate(_text(rel).splitlines(), 1):
            if _OLD not in line:
                continue
            stripped = line
            for ok in _ALLOWED_OLD:
                stripped = stripped.replace(ok, "")
            if _OLD in stripped:
                offenders.append(f"{rel}:{n}: {line.strip()}")
    assert not offenders, "还有显示文字写着旧名字：\n" + "\n".join(offenders)
