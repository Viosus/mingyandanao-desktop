"""生成 `bll/inbox/legacy_template.py`：随程序发过的每一版收件清单模板里，清单那几段每一格的指纹（2026-10-21）。

为什么要它：`tools/first_run_setup.py` 装机那天把模板整份抄成 `_internal/config/inbox.yaml`、之后覆盖安装从不改它，
数据盘上也有人整份抄过模板。`bll/inbox/config._layered` 把那一份逐键盖在新模板上——抄来的老清单就把新版改过的项、
同义词、表单键映射原样盖回旧的（2026-10-14 那一次只为 12 项手写了 `LEGACY_ITEMS`）。现在按「和随程序发过的某一版
逐字一样 = 抄来的、没人改过」认：一格的指纹落在这里，就当没写，照新模板；人改过一个字的照人的来。

用法（模板的 items / synonyms / negations / packaging_words / text_patterns / form_draft_keys 改了之后，**在提交之前**跑）：

    .venv\\Scripts\\python.exe tools\\make_inbox_legacy.py

它读 git 里 `config/inbox.example.yaml` 的每一版（含当前工作树那一份），把这几段每一格的指纹写进模块。
只读 git，不碰数据盘。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = "config/inbox.example.yaml"
OUT = ROOT / "bll" / "inbox" / "legacy_template.py"
#: 认「抄来的」的那几段（开关类的段不认：人把一个旋钮改回某个老缺省是正当的，不能当成没写）
SECTIONS = ("items", "synonyms", "negations", "packaging_words", "text_patterns", "form_draft_keys")


def fingerprint(value) -> str:
    """一格的指纹：键排好序的 JSON 的 sha1 前 16 位。`bll/inbox/config` 用同一个算法比。"""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _versions() -> list[str]:
    revs = subprocess.run(["git", "log", "--format=%H", "--", TEMPLATE], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout.split()
    out = []
    for rev in revs:
        got = subprocess.run(["git", "show", f"{rev}:{TEMPLATE}"], cwd=ROOT, capture_output=True,
                             encoding="utf-8")
        if got.returncode == 0:
            out.append(got.stdout)
    current = ROOT / TEMPLATE
    if current.is_file():
        out.append(current.read_text(encoding="utf-8"))
    return out


def collect() -> dict:
    found: dict = {s: {} for s in SECTIONS}
    for text in _versions():
        try:
            doc = yaml.safe_load(text) or {}
        except yaml.YAMLError:
            continue
        for section in SECTIONS:
            part = doc.get(section)
            if not isinstance(part, dict):
                continue
            for key, value in part.items():
                found[section].setdefault(str(key), set()).add(fingerprint(value))
    return found


def render(found: dict) -> str:
    lines = [
        '"""随程序发过的收件清单模板里，清单那几段每一格的指纹（由 `tools/make_inbox_legacy.py` 从 git 生成，别手改）。',
        "",
        "`bll/inbox/config._drop_legacy` 用它认数据盘 / 安装目录那份 inbox.yaml 里哪几格是照某一版模板原样抄来的：",
        "抄来的当没写、照新模板；人改过的照人的来。改了模板的清单那几段，提交前重跑一次生成。",
        '"""',
        "",
        "SHIPPED: dict = {",
    ]
    for section in SECTIONS:
        lines.append(f"    {section!r}: {{")
        for key in sorted(found[section]):
            hashes = ", ".join(repr(h) for h in sorted(found[section][key]))
            lines.append(f"        {key!r}: frozenset({{{hashes}}}),")
        lines.append("    },")
    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> int:
    found = collect()
    OUT.write_text(render(found), encoding="utf-8")
    total = sum(len(v) for part in found.values() for v in part.values())
    print(f"写好 {OUT.relative_to(ROOT)}：{sum(len(p) for p in found.values())} 格、{total} 个指纹")
    return 0


if __name__ == "__main__":
    sys.exit(main())
