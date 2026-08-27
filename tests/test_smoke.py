"""冒烟测试：依赖可导入、QSS 可加载、离屏自检可跑通。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_third_party_imports() -> None:
    import ezdxf  # noqa: F401
    import httpx  # noqa: F401
    import openpyxl  # noqa: F401
    import pdfplumber  # noqa: F401
    import pydantic  # noqa: F401
    import xlrd  # noqa: F401
    import yaml  # noqa: F401


def test_theme_tokens() -> None:
    sys.path.insert(0, str(ROOT))
    from bll.widgets.theme import ACCENT, T, THEME_KEYS

    assert T.bg_app == "#05070c"
    assert T.brand_green == "#27c06b"
    assert set(THEME_KEYS) == {"order", "check", "chat", "dwg"}
    assert ACCENT["chat"] == "#53B2CF"


def test_selftest_offscreen() -> None:
    """离屏建全部页面：QSS 加载、八页构建、退出干净。"""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--selftest"],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    assert "selftest ok" in proc.stdout
