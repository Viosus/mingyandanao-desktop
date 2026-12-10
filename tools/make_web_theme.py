"""从 `bll/widgets/theme.py` 生成网页版的主题文件（2026-10-26 网页版第 0 期）。

配色的唯一真值源是 `theme.py` 的 LIGHT / DARK 两张表（2026-10-12 拂晓蓝 + Slate 灰）；网页版不另配一份，
跑这个工具生成两份文件，`tests/test_web_theme.py` 钉着「生成出来的与仓库里的一字不差」——改了 theme.py 不重跑，测试就红：
- `web/client/src/theme/tokens.css`：`:root[data-theme="light"|"dark"]` 上的 CSS 变量，`bg.app` → `--bg-app`；
  圆角 `RADIUS` → `--radius-button` 这一类；
- `web/client/src/theme/tokens.ts`：同样的两张表交给 Ant Design Vue 的主题（主色、圆角、底色、字色）。
跳过 `eye.*`（小眼睛网页版不做）。

用法（仓库根目录）：
    .venv\\Scripts\\python.exe tools\\make_web_theme.py          # 写文件
    .venv\\Scripts\\python.exe tools\\make_web_theme.py --check  # 只比对，不一样就退出码 1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "web" / "client" / "src" / "theme"
CSS = OUT_DIR / "tokens.css"
TS = OUT_DIR / "tokens.ts"
SKIP_PREFIXES = ("eye.",)
HEADER = "由 tools/make_web_theme.py 从 bll/widgets/theme.py 生成，别手改；改配色改 theme.py 再重跑"


def var_name(key: str) -> str:
    return "--" + key.replace(".", "-")


def _table(mode: str) -> dict:
    from bll.widgets import theme

    src = theme.LIGHT if mode == "light" else theme.DARK
    return {k: v for k, v in src.items() if not k.startswith(SKIP_PREFIXES)}


def render_css() -> str:
    from bll.widgets import theme

    lines = [f"/* {HEADER} */", ""]
    for mode, selector in (("light", ':root,\n:root[data-theme="light"]'), ("dark", ':root[data-theme="dark"]')):
        lines.append(selector + " {")
        lines.append(f"  color-scheme: {mode};")
        for key, value in _table(mode).items():
            lines.append(f"  {var_name(key)}: {value};")
        if mode == "light":
            for key, px in theme.RADIUS.items():
                lines.append(f"  --radius-{key}: {px}px;")
            lines.append(f"  --icon-scale: {theme.ICON_SCALE};")
        lines.append("}")
        lines.append("")
    return "\n".join(lines)


def render_ts() -> str:
    from bll.widgets import theme

    def obj(data: dict) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2)

    return "\n".join([
        f"// {HEADER}",
        "",
        f"export const LIGHT: Record<string, string> = {obj(_table('light'))};",
        "",
        f"export const DARK: Record<string, string> = {obj(_table('dark'))};",
        "",
        f"export const RADIUS: Record<string, number> = {obj(dict(theme.RADIUS))};",
        "",
        f"export const ICON_SCALE = {theme.ICON_SCALE};",
        "",
        f"export const DEFAULT_MODE = {json.dumps(theme.DEFAULT_MODE)};",
        "",
    ])


def outputs() -> dict:
    return {CSS: render_css(), TS: render_ts()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="只比对，不写")
    args = ap.parse_args(argv)
    stale = []
    for path, text in outputs().items():
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        if old == text:
            continue
        if args.check:
            stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        print(f"写了 {path.relative_to(ROOT)}")
    if stale:
        print("这些文件与 theme.py 对不上：" + "、".join(str(p.relative_to(ROOT)) for p in stale))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
