"""生成 `bll/knowledge/legacy_rule_hashes.py`：随程序发过的每一版转换规则里，每一条的指纹。

用法（仓库根目录，要有 git 历史）：
    .venv\\Scripts\\python.exe tools\\make_legacy_rule_hashes.py

为什么要它（2026-09-30 转换规则并进规则库，`bll/knowledge/migrate_rules.py` 文件头第 2 步）：
升级上来的机器上那份 `prompt_doc_format.md` 里，大多数条目是**装机那天随程序铺出来、从没改过的**。
这些不能交成提议（几十台机器各交一遍同样的出厂内容，审核的人要逐条点掉），而且它们已经被新版随包的
规则替了。认「出厂原样」只能靠指纹：git 里这份文件的每一个版本逐条算一遍，并起来就是全部出厂过的样子。

`config/prompt_doc_format.md` 在 2026-09-30 从仓库删掉了，所以这个脚本读的是 git 历史，不是工作树。
历史版本不会再变，生成一次就够；重跑结果不变。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = ROOT / "bll" / "knowledge" / "legacy_rule_hashes.py"
PATH = "config/prompt_doc_format.md"


def _versions() -> list[tuple[str, str]]:
    shas = subprocess.run(["git", "log", "--format=%h", "--all", "--", PATH], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.split()
    out = []
    for sha in shas:
        # 删掉这份文件的那一笔里读不到它：跳过
        got = subprocess.run(["git", "show", f"{sha}:{PATH}"], cwd=ROOT, capture_output=True)
        if got.returncode == 0:
            out.append((sha, got.stdout.decode("utf-8")))
    return out


def main() -> int:
    from bll.knowledge.migrate_rules import entries_of, fingerprint

    hashes: set[str] = set()
    versions = _versions()
    for _sha, text in versions:
        for entry in entries_of(text):
            hashes.add(fingerprint(entry.section, entry.text))
    lines = [
        '"""随程序发过的每一版转换规则里每一条的指纹（`tools/make_legacy_rule_hashes.py` 生成，别手改）。',
        "",
        f"来自 git 里 `{PATH}` 的 {len(versions)} 个版本（{'、'.join(s for s, _t in versions)}），",
        f"共 {len(hashes)} 个指纹。迁移时对得上的条目算「出厂原样」，不交成提议（`migrate_rules.py`）。",
        '"""',
        "",
        "SHIPPED = frozenset({",
    ]
    lines += [f'    "{h}",' for h in sorted(hashes)]
    lines.append("})")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"写好了：{OUT}（{len(versions)} 个版本，{len(hashes)} 个指纹）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
